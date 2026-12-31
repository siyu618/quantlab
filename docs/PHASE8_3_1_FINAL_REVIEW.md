# Phase 8.3.1 — Final Review & Hardening

Date: 2026-12-31 (Asia/Shanghai). Branch: `phase8-3-1-trading-integrity` (base commit `cd3c7c8`).
Scope: final hardening of benchmark continuity, integration of independent reconciliation into the daily pipeline gate, multi-day execution replay, real 2026-12-31 status check, final real AI acceptance, and full regression. **Phase 8.4 was not started.**

## 1. Three external review findings — independent verification

| # | External finding | Verdict | Reproduction / root cause | Fix |
|---|---|---|---|---|
| 1 | Benchmark cross-day NAV continuity: stored legacy placeholder `1.0` may be used as compounding base | **Confirmed (P1, real for multi-day B001/B002)** | Synthetic fixture: Day1 legacy ORIGINAL placeholder `nav=1.0` although authoritative B001 Day1 return was `-0.0004831`; old `_update_benchmark_nav` used `prev_nav = hist[-1]["nav"] = 1.0`. Day2 stored B001 NAV became **1.000736** while continuous authoritative NAV was **1.000252** (Day1 return lost). B002 uses the same code path; a custom B002 fixture (+1%, +1%, −2%) confirms the same loss without the fix. Production 2026-12-30 B001/B002 placeholders are still `1.0` and were not rewritten. | New unified `benchmark_cumulative_nav()` resolver recomputes the matched return path from inception to target strictly from local standardized data (never stored NAV as base), caches per data-version + data dir, does not cache failures, rejects missing intermediate dates explicitly, ignores dates > target, and is used by pipeline `_update_benchmark_nav`, reconciliation, benchmark_check/web benchmark view, overview chart series, performance API, dashboard and AI tools. Stored placeholder history is preserved; reconciliation emits `BENCHMARK_STORED_PLACEHOLDER`/`BENCHMARK_PRIOR_PLACEHOLDER` warnings and checks newer rows against authoritative NAV. |
| 2 | Independent reconciliation not wired into daily pipeline Step 11 | **Confirmed (P1, integration gap)** | Step 11 only called `AccountService.reconcile`; independent module was CLI/Web/audit only. A deleted NAV record or tampered position table entry could pass the old path on a day where old invariants did not cover it. | Step 11 now runs **Existing Reconciliation → Independent Reconciliation → Integrity Gate** with explicit `PASS` / `WARNING` / `ERROR` / `UNAVAILABLE`, per-account block status, benchmark-vs-accounting separation, diagnostics, Notification Center alerts and safe recovery. No second pipeline was built. |
| 3 | Multi-day V1/V2 execution replay unsupported | **Confirmed (P2, feature gap)** | `replay_v1_v2` returned `UNSUPPORTED_MULTI_DAY_REPLAY` whenever prior nav/inception existed. | Added validated prior-state loader (`nav_history` snapshot before target + as-of pending orders/ledger/trades; never current positions), sequential multi-day simulation, per-day outputs, prior-state provenance, V1/V2 day/total diffs, order-outcome propagation, explicit `UNSUPPORTED_PRIOR_STATE` and `UNSUPPORTED_FULL_STRATEGY_REPLAY`. |

## 2. Benchmark multi-day continuity results

**Resolver contract** (`src/quantlab/paper/benchmark.py::benchmark_cumulative_nav`):
- Uses `benchmark_for_account` per trading day from inception through target (first day open→close, later days close→close); only dates ≤ target are read.
- Missing intermediate day → `MISSING_BENCHMARK_DATA` with `missing_date`, no silent skip; failed dates are not cached, so a later data sync recovers.
- Weekend/non-trading target → `NOT_TRADING_DAY` (`nav=None`), never 0/fabricated.
- Cache key includes data version + data directory; no cross-store/cross-version collision.
- Resolver result includes `nav`, `prev_nav`, `daily_return`, `n_days`, `dates`, `source=recomputed_from_local_standardized_data`, `stored_history_used_as_base=false`; benchmark-check records also expose `authoritative_stored_history_used_as_base=false`.

**Verified scenarios (synthetic TEST DATA unless noted)**:
- **B002 explicit path**: Day1 open 100→close 101 (+1%), Day2 close 102.01 (+1%), Day3 close 99.9698 (−2%): cumulative `1.01 × 1.01 × 0.98 = 0.999698`; Day2 prev NAV `1.01`; Day3 daily return `−2%`; as-of Day2 query unchanged by future Day3 data.
- **B001**: Day1/Day2/Day3 compounded from EW open→close/close→close; pipeline Day2/Day3 stored NAV exactly equals resolver (`1.000252` on Day2, not the contaminated `1.000736`). Day3 `daily_pnl` equals equity − `initial × authoritative prev_nav` (not placeholder predecessor).
- **Legacy placeholder**: Day1 stored `nav=1.0` preserved untouched; Day2/Day3 corrected; reconciliation passes with `BENCHMARK_PRIOR_PLACEHOLDER` warning; Web `benchmark-check` exposes `authoritative_nav` and `authoritative_series`; dashboard `benchmark_nav_source=authoritative_recomputed`; real 2026-12-30 dashboard B002 series shows `1.004216` (not placeholder 1.0), P005 `relative_nav=1.00136`.
- **Boundary cases**: missing intermediate bar (Day2) → unavailable + recovery after restore; weekend → `NOT_TRADING_DAY`; cross-year 2024-12→2025-01 51-day path READY; historical as-of after later rows ignores future state; repeated pipeline run on a settled date remains idempotent; B001 and B002 both validated.

## 3. Integrated reconciliation gate — failure injection matrix

Flow in Step 11: `daily settlement → existing reconcile → independent reconcile (timeout/exception/empty guarded) → integrity gate → block affected accounts / suppress excess / notify`. Step status keeps backward-compatible `COMPLETED` / `COMPLETED_WITH_WARNINGS` / `COMPLETED_WITH_ERRORS`; account status `RECONCILIATION_BLOCKED` blocks further settlement/orders; original orders/trades/ledger are never deleted. No migration is applied.

| Fault (isolated synthetic DB copy) | Detection | Gate outcome | Evidence |
|---|---|---|---|
| Cash tampered (+10,000) | existing cash/equity + independent cash rebuild | P001 ERROR / blocked; step `COMPLETED_WITH_ERRORS`; notification `DAILY_PIPELINE_FAILED` | `test_integrated_gate_blocks_cash_tamper_and_notifies` |
| Position quantity tampered (+100) | existing + independent `POSITION_REBUILD`/`POSITIONS_TABLE_REBUILD` | P001 ERROR / blocked | parametrized `position_qty` |
| Duplicate trade inserted | existing + independent duplicate/order/ledger checks | P001 ERROR / blocked | parametrized `duplicate_trade` |
| Duplicate fee ledger event | per-type fee count + existing fee count | P001 ERROR / blocked | parametrized `duplicate_fee` |
| NAV record deleted | `MISSING_NAV_HISTORY` (trades on missing date) / rebuild | P001 ERROR / blocked | `test_deleted_nav_record_is_detected_by_integrated_gate` |
| Wrong benchmark NAV (`B002=1.5`) | `BENCHMARK_HISTORY_MISMATCH` against authoritative path | B002 ERROR; `benchmark_ok=false`; `excess_publishable=false`; paper absolute accounts not blocked | `test_wrong_benchmark_nav_is_detected_and_excess_is_not_publishable` |
| Future-dated ledger row (2028) | all queries bounded ≤ date; `LATER_ROWS_EXCLUDED` warning | no block; warning; as-of P001 PASS/WARNING | `test_future_dated_rows_are_asof_excluded_not_blocking` |
| Independent module raises exception | `INDEPENDENT_RECONCILIATION_EXCEPTION` | all 7 PAPER accounts ERROR / blocked; diagnostics retained | `test_independent_reconciliation_exception_timeout_empty_block_all` |
| Independent timeout | daemon thread + timeout (`reconciliation_timeout_s`) → `INDEPENDENT_RECONCILIATION_TIMEOUT` | all 7 blocked | same test |
| Independent returns empty results | `INDEPENDENT_RECONCILIATION_EMPTY` | all 7 blocked | same test |
| Benchmark data missing | benchmark authority unavailable → `BENCHMARK_UNAVAILABLE` warning; benchmark account UNAVAILABLE | `accounting_ok=true`; `excess_publishable=false`; no paper block; step `COMPLETED_WITH_WARNINGS` | `test_benchmark_missing_data_keeps_absolute_accounting_and_suppresses_excess` |
| Crash before validation completes | Step 11 raises → `FAILED`, steps 12–17 `SKIPPED_GATE_CLOSED`, no duplicate trades | retry same run restores Step 11 and completes; trade count identical | `test_crash_before_validation_recovers_on_retry_without_duplicate_trades` |
| Safe recovery | `recover_blocked_account`: both reconciliations must pass; dry-run default; `--apply` unblocks | REFUSED while inconsistent; `RECOVERABLE_DRY_RUN`; then `ACTIVE`, trades preserved, audited correction ledger event | `test_safe_recovery_dry_run_and_apply`, CLI `paper recover` |

Notifications are created only when the assistant store exists (`<artifacts>/web_agent/assistant.sqlite`), deduped per mode/date/account. Dashboard exposes `reconciliation.integrity_level`, `accounting_ok`, `benchmark_ok`, `excess_publishable`, `integrity_reasons`, `integrity_warnings`. Real 2026-12-30 audit: 9/9 PASS, 0 errors, 9 preserved-placeholder warnings, level `WARNING`, cross-surface 5/5 pass, `excess_publishable=true`.

## 4. Multi-day execution replay results

Engine: `load_prior_execution_state` + `_replay_range` + `replay_v1_v2_multi_day`; single-day `replay_v1_v2` delegates to the same engine. Prior state comes only from:
- latest `nav_history` row strictly before the replay start (cash buckets, positions quantity/average cost/last price, previous NAV/equity), with snapshot completeness required;
- pending orders before start (`requested_quantity − trades before start`, never current `filled_quantity`), trades/ledger before start, prior execution model version provenance; current `positions`/`accounts` are never used (tested by corrupting current state after target date — replay unchanged).
- Missing/incomplete state → `UNSUPPORTED_PRIOR_STATE`; missing full-strategy regeneration → `UNSUPPORTED_FULL_STRATEGY_REPLAY`; non-trading range → `NO_TRADING_DAYS`.

Per-day outputs: start state, cash buckets, market value, equity, daily PnL, daily return, NAV, commission, transfer fee, stamp duty, slippage, impact, turnover, fills, pending orders, corporate actions, execution anomalies, missing-price symbols, reconciliation status. Replay class `FIXED_ORDERS` (frozen order instructions from DB); same initial capital/positions/orders/market data/fee params for V1 and V2; order-outcome propagation reported via `order_outcome_differences`.

**Verified scenarios**:
- **Real 2026-12-30 (read-only)**: 7 accounts, 210 trades; V2 equity **6,961,765.79**, PnL **−38,234.21**, cash **156,018.47**, market value **6,805,747.32**; V2−V1 cash/equity/PnL/commission/transfer/stamp/slippage/impact all **0.00**; only `execution_notional=-3,428.36` and `execution-high=-23` differ. Current production data supports 1 valid replay day; requested range is clamped to the earliest account inception (2026-12-30) instead of fabricating pre-inception flat days.
- **Synthetic 3-day pipeline**: Day1 buy (21 fills), Day2 rebalance sell, Day3 hold; replay V1/V2 cash/MV/equity/daily PnL match original pipeline day by day within 0.05 CNY; V1=V2 economic diffs 0.00.
- **Cash constraint**: 5,000,000-share buy partially filled/rejected by affordability; available cash never negative; reconciliation PASS; V1/V2 identical.
- **Suspension/deferral/recovery**: Day2 missing bar → `DEFERRED` anomaly, order carried in `pending_orders_end`; Day3 bar restored → filled.
- **Corporate actions**: Day2 ex-date cash dividend + transfer/bonus shares applied to previous-close holdings; replay matches pipeline equity/cash.
- **Cross-year**: 2024-12→2025-01 51 trading days, no orders, reconciliation PASS, V1/V2 diff 0; weekend → `NO_TRADING_DAYS`.
- **T+1 / limit / fees**: inherited broker rules (existing broker tests) plus state available quantity excludes same-day buys; rebalance sell on Day2 only uses prior-day holdings; fee identities and effective/execution notional preserved.
- Single-day prior-state tests: missing prior snapshot after inception with no trades is unsupported; corrupting current positions/accounts does not alter historical replay.

## 5. 2026-12-31 actual status (read-only)

- **Latest complete trading day: 2026-12-30** (stock_bars latest = index_bars latest = 2026-12-30; data_version `dv_5d0a2d11d41b`).
- **2026-12-31 is a trading day** per `trade_calendar` (calendar check ok: 9,040 dates, 1990-12-19→2027-12-31, 0 duplicates/weekend dates), but **data is not ready**: readiness overall `WAITING_FOR_PROVIDER`; `stock_bars` latest 2026-12-30 missing 5,576 symbols; `index_bars` latest 2026-12-30 missing 4 indices (`000300`, `000905`, `000852`, `932000`); corporate_actions/trade_calendar READY. Health overall `WAITING` (data WAITING, missing_count 5,580 incl. 4 indices).
- **Daily sync for 2026-12-31 has not completed** and no 12-31 bars are present. No production sync or daily pipeline was run during this review (gate not bypassed; production data/accounts left untouched). The standard non-destructive sync path remains `quantlab data readiness`/`daily run` once provider publishes; readiness gate will block until complete.
- **Production paper DB**: latest nav/trading date 2026-12-30; `daily_runs` latest `2026-12-30 COMPLETED_WITH_WARNINGS`; no 2026-12-31 settlement or orders. Accounts remain ACTIVE at 12-30 values (P001 989,441.77 / P002 983,840.54 / P003 1,005,611.18 / P004 995,784.10 / P005 1,005,581.59 / P006 995,579.71 / P007 985,926.90; aggregate PnL −38,234.21 — table in §8).
- **Frozen prospective signals unchanged**: 9 `paper_predictions` for target 2026-12-30 (`FORWARD_PAPER_IMPORTED_READONLY`, source `forward_ledger`) retained with unchanged content hashes (9-row hash `743b2415259064e70b697f053a531e9f`); forward DB 9 TRUE_PROSPECTIVE (WAITING_FOR_EXIT) + 9 BACKFILLED (8 EVALUATED, 1 PARTIALLY_EVALUATED); 9 evaluation records with **0 valid realised returns**. Daily observation: 9 TRUE_PROSPECTIVE V3 observations frozen 2026-12-31 09:14 CST before open (signal 2026-12-30, target 2026-12-31, 5,028 eligible, `PERSISTENCE_CONFIRMED_V3`).
- **Previous 4 missing adjustment-factor stocks**: still unrefreshed — `adj_factors` max effective_date 2026-12-24, **0** rows dated 2026-12-30; `000688` latest 2026-04-24, `000833` 2026-05-29, `600909` 2026-07-14, `603100` 2026-05-25, while `stock_dividends` has 2026-12-30 ex-date cash dividends for all four (0.52/0.10/0.10/0.30). Not fabricated; known data gap (source snapshot stale since 12-24). No 2026-12-31 adj factors yet.
- **Latest real forward evidence**: 0 valid realised returns; all 9 TRUE_PROSPECTIVE records are WAITING_FOR_EXIT; 2026-12-31 target not settled. Real account performance is therefore only the 2026-12-30 first-day result (table in §8).

## 6. Real AI Assistant final acceptance (8 questions)

Run: `scripts/phase83_1_ai_acceptance.py --suite final`, real `claude_code` runtime through restricted tool gateway, production data read-only, isolated temp runtime; sanitized evidence `docs/acceptance/phase8_3_1_final_ai_acceptance.{md,json}`. All 8 READY, failure 0/8, **unknown account ids 0 and unknown tool-argument account ids 0** (validation now checks both answers and tool call arguments against `paper.sqlite` accounts). Tools used include `get_account_summary`, `get_forward_summary`, `get_forward_quality`, `get_account_daily_pnl`, `compare_accounts`, `get_data_coverage`, `get_system_health`, `get_account_performance`, `get_pipeline_status`, `get_execution_replay`, `get_execution_parity`, `get_data_quality`.

| Q | Topic | Answer verdict (tool-grounded) |
|---|---|---|
| f1 | Latest complete day / 12-31 readiness | 2026-12-30 complete; 2026-12-31 is a trading day but WAITING_FOR_PROVIDER; data_version dv_5d0a2d11d41b |
| f2 | 7 accounts over all valid forward days | Corrected rerun: only 1 settled forward day (2026-12-30), all P001–P007 first-day; table of 7 accounts; explicitly distinguishes TRUE_PROSPECTIVE (9 WAITING_FOR_EXIT, 0 valid realised returns), BACKFILLED (9), synthetic; no false 0.00 discrepancy after unknown account-id tool fix |
| f3 | Beat CSI500 & interval | Only P003 (+0.1395%) and P005 (+0.1366%) beat CSI500; matched interval open→close +0.4216%; standard close→close −0.0732% disclosed; derived view not stored placeholder |
| f4 | Placeholder NAV impact | Account NAVs unaffected (1 day); benchmark NAV field affected: stored 1.0 placeholder flagged, authoritative recomputed values used (B002 1.004216, B001 0.986717); original DB not rewritten |
| f5 | Accounting pass & warnings | PASS / level WARNING, 0 errors, 9 preserved benchmark-placeholder warnings; excess publishable; 2 INFO risk alerts disclosed; execution costs explicit 2,120.97 vs all-in 5,549.33 distinguished; malformed tool output recovered by clean-answer repair retry |
| f6 | V1/V2 multi-day replay | Economic diffs all 0.00; only execution_notional −3,428.36 and execution-high count −23; current real data only supports 1 replay day (2026-12-30); prior states INITIAL_CAPITAL; ranges before inception are rejected (not fabricated flat days) |
| f7 | Benchmark missing trust boundary | Corrected rerun: current index_bars READY but stale window and 4 missing adj factors disclosed; absolute/identity/accounting evidence remains trustworthy; relative/excess suppressed when benchmark unavailable; no B001 aggregate misattribution |
| f8 | Long-term efficacy | Insufficient: 0 valid realised returns, 1 independent observation day; explicitly inconclusive; no single-day/short-sample efficacy claim |

Timings (final suite, f2/f5/f6/f7 regenerated after review fixes): f1 14.45s/2 tools, f2 23.63s/6, f3 18.81s/3, f4 35.88s/8, f5 32.25s/8, f6 45.85s/8, f7 27.43s/6, f8 14.91s/3. One malformed tool-request markup in f5 was recovered by the new clean-answer repair retry (no placeholder answer).

## 7. Production data protection evidence

- Before/after this session (read-only checks and isolated tests only): `paper.sqlite` SHA-256 `f98c2f7c136ba545c2125014464c9f5c9cb0ef31a6712958544a5dfaee927c6a`; `forward.sqlite` `0f96312770901ad00ebb42e237bd8a17d1677bd10ac8e1779a5724842bb5a700`; `daily_observation/daily.sqlite` `22f633f0e1d125e71110d23eaeafeffca8abc96feb8c40b896d34f804f600a51` — unchanged.
- No migration applied; V2 columns not added to production; no production orders/trades/ledger/nav/predictions/observations modified; no broker/live orders; no timers installed; temp fixtures and AI runtime under `/tmp`/pytest tmp; no `data/` or `artifacts/` committed.
- Known production state difference: normal scheduled/automated data task for 2026-12-31 has not produced data; we did not run production trading/settlement to force it.

## 8. Real accounts snapshot (2026-12-30, read-only)

| Account | Strategy | Status | Total equity (CNY) | Daily PnL (CNY) |
|---|---|---|---:|---:|
| P001 | low_amount_top30 | ACTIVE | 989,441.77 | −10,558.23 |
| P002 | min_float_market_cap_top30 | ACTIVE | 983,840.54 | −16,159.46 |
| P003 | low_volatility_top30 | ACTIVE | 1,005,611.18 | +5,611.18 |
| P004 | ivol_proxy_top30 | ACTIVE | 995,784.10 | −4,215.90 |
| P005 | max_lottery_low_top30 | ACTIVE | 1,005,581.59 | +5,581.59 |
| P006 | reversal20_negative_control | ACTIVE | 995,579.71 | −4,420.29 |
| P007 | random_top30_seed20260101 | ACTIVE | 985,926.90 | −14,073.10 |
| **Aggregate** | 7 PAPER | — | **6,961,765.79** | **−38,234.21** |

B001/B002 are theoretical benchmark accounts; their ORIGINAL stored 2026-12-30 NAV remains placeholder `1.0` with derived authoritative NAV `0.986717` (B001) / `1.004216` (B002).

## 9. Full regression results

- Backend: `uv run ruff check .` clean; `uv run pytest -q -p no:warnings` **630 passed, 2 skipped** (632 collected; new tests: benchmark continuity/as-of 4, integrated gate/fault injection/recovery 13, multi-day replay 5; existing tests not deleted/weakened except one Phase 8 synthetic contract updated to the honest benchmark-unavailable expectation `relative_csi500_return=None` when bars are missing, documented in §10).
- Frontend: `npm run typecheck` pass; `npm run lint` 0 errors (86 warnings); `npm test` 50 passed; `npm run build` pass; `npx playwright test` **28 passed** (verified against isolated DEMO server).
- Real data/CLI checks: `paper audit --date 2026-12-30` exit 0 PASS 9/9 0 errors 9 warnings; `paper execution-replay --start 2026-12-30 --end 2026-12-30 --json` exit 0 matches original; real AI final 8/8 READY; production hashes unchanged.
- Benchmark continuity tests: `test_benchmark_authoritative_cumulative_nav_ignores_placeholders_and_missing_days`, `test_pipeline_benchmark_continuity_ignores_legacy_placeholder_history`.
- Multi-day replay tests: `tests/unit/test_phase8_3_1_replay_multi_day.py` (4 tests).
- Reconciliation failure injection: `tests/unit/test_phase8_3_1_final.py` (11 tests).

## 10. Independent review

Three independent reviewer agents read the code/tests directly before merge (A benchmark/PIT, B reconciliation/replay, C real data/AI/dashboard).

| Review finding | Severity | Resolution / re-verification |
|---|---|---|
| A-P1-1 first NAV row after inception still used open→close via `benchmark_for_account(has_prior_nav=False)` | P1 | Fixed: benchmark_check and reconciliation replace `bm` with authoritative resolver last observation (close→close when first NAV row is after inception); test `test_benchmark_first_nav_row_after_inception_uses_authoritative_close_to_close_and_b001_mapping`. |
| A-P1-2 / B-P1-2 reconciliation read NAV history without `<= td`, future NAV/accounts affected historical date | P1 | Fixed: NAV query bounded `<= td`; global latest nav date gates current-state checks; new as-of test with future B002 NAV + current accounts tamper passes. |
| A-P2-1 PAPER `benchmark_id=B001` mapping inconsistent / cache key ignored benchmark_id | P2 | Fixed: bench key and authority use account benchmark_id; test covers B001 mapping. |
| A-P2-2 resolver fabricated READY pre-inception / empty-calendar single day | P2 | Fixed: `BEFORE_INCEPTION` / `MISSING` with explicit reasons; test added. |
| A-P2-3 PAPER NULL inception authority used target day | P2 | Fixed: falls back to first NAV row date; test added. |
| A-P2-4 historical `AccountService.reconcile(trading_date=...)` mixes live current state | P2 (non-blocking) | Default no-date now uses max current/ledger/trade date. Explicit historical date still uses current accounts/positions for old-service checks; independent reconciliation/replay are as-of; documented limitation for historical pipeline re-runs. |
| B-P1-1 replay missed prior pending orders whose current status was FILLED after start; pending SELL over-froze availability; aggregate frozen cash | P1 | Fixed: as-of pending selection excludes only REJECTED/CANCELLED/EXPIRED; remaining = requested − trades before start; pending sells do not freeze availability; per-order `frozen_outstanding` from meta; test covers prior pending sell filled on d2. |
| B-P2-1 replay ignored delisting settlement | P2 | Fixed: settles delisted holdings at last valid close × (1−haircut) with corporate-action record; test added. |
| B-P2-2 replay reconciliation tautological / no fee identity | P2 | Fixed: independent expected-cash ledger check + available cash ≥ 0 + per-fill fee identity + equity identity. |
| B-P2-3 recovery default date / notification left open | P2 | Fixed: CLI default uses account's latest NAV date; correction ledger uses recovered date; matching blocked notification resolved on apply; test added. |
| B-P2-4 step11 diagnostics duplicated; accounting_ok false on benchmark-only error | P2 | Fixed: dedupe by account/date/code/field/expected/actual; `accounting_ok` based on paper blocking/run health only. |
| C-P1-1 replay fabricated flat pre-inception days | P1 | Fixed: wholly pre-inception range returns `BEFORE_INCEPTION`, mixed inception returns `UNSUPPORTED_MIXED_INCEPTION_RANGE`, prior-state before inception rejected; test added. |
| C-P1-2 `get_account_daily_pnl` accepted unknown account ids; nav date unfiltered; acceptance f2 false discrepancy | P1 | Fixed: tool validates account id and filters nav by account; acceptance script validates tool-argument account ids; f2/f7 regenerated with 0 unknown answer/tool ids and correct 7-account table. |
| C-P2 dashboard integrity null/benchmark cards placeholder/stray doc text | P2 | Fixed: dashboard derives read-only integrity for older step11 rows, benchmark cards use authoritative NAV; docs corrected. |
| C-P2 f7 B001 misattribution | P2 | Fixed by f7 rerun after tool validation; answer no longer attributes aggregate figures to B001. |

**Independent re-review confirmation**: A/B/C re-read the fixed code and reran targeted read-only tests (33 + 54 targeted tests) and each confirmed **no remaining P0/P1 and no merge blocker**. Reviewer A also noted three cosmetic/latent P2s; the first two (`rec.is_first_day` metadata mismatch, benchmark-account NULL inception in history loop) and the attribution B001 gap were fixed as well. B's remaining notes (historical `AccountService.reconcile` live-state mixing, replay order-expiry/cancellation model, notification matching) are addressed where low-risk (exact notification segment match) or documented in §11; C's notes are resolved (timestamps/validation/dashboard/tools/docs).

## 11. Unresolved issues / limitations

- **External model latency**: p95 targets still not met (final suite e2e max 45.85 s; no 10 s simple target for f2/f4/f5/f6). Model/service outside QuantLab control.
- **Data provider**: 2026-12-31 stock/index bars unavailable at check time (`WAITING_FOR_PROVIDER`); 4 adj-factor stocks (`000688/000833/600909/603100`) remain stale (max effective 2026-12-24) due upstream snapshot; no fabrication. 12-31 settlement/returns remain pending; 0 valid realised forward returns.
- **Replay limitations**: frozen-order carry-over models `DEFERRED`/`PARTIALLY_FILLED` without OMS 5-trading-day expiry or intra-range new-target cancellation; same-day corporate-action + delisting ordering follows replay's settlement-before-dividend order; delisting haircut comes from account config_json (default 0). Historical `AccountService.reconcile(trading_date=...)` (old path) still mixes current accounts/positions with as-of ledger; the independent reconciliation/replay paths are fully as-of. Replay still supports only frozen-order replay (`FIXED_ORDERS`); full-strategy replay (regenerate signals/targets under alternative execution) explicitly returns `UNSUPPORTED_FULL_STRATEGY_REPLAY`. Replay assumes prior frozen orders are the same order inputs for V1/V2; differences in order outcomes due to capital constraints are reported but not remapped to new strategy target orders. Historical-data availability limits real multi-day replay to 1 day (2026-12-30) today.
- **Benchmark B001**: gross price-return equal-weight proxy (no costs/dividends), local universe based on `stock_list ∪ delistings` PIT; not a tradable portfolio. B002 local index only.
- **Synthetic tests** are TEST DATA and never described as real forward outcomes; production historical rows are preserved untouched; only derived read-only views are corrected.
- **Remaining known QA gap**: frontend Playwright suite has no new Phase 8.3.1-specific UI case for the new integrity badge text; backend web endpoint tests and visual capture script cover the new views; this is non-blocking and can be extended in Phase 8.4.

## 12. Phase 8.4 readiness assessment

**READY to start Phase 8.4 after this branch is merged**, subject to the final regression gate in §9. All confirmed P0/P1 findings from the external review and the three independent reviewers are resolved; benchmark continuity, integrated reconciliation blocking, multi-day replay, real-data safety and AI tool honesty are verified. Remaining items (2026-12-31 provider data pending, 4 stale adj factors, replay limitations, external model latency) are documented data-operations/scope limitations, not code blockers. **No Phase 8.4 code or new agent orchestration framework was introduced in this task.**
