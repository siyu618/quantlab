# Phase 8.3.1 — Independent Review & Resolution

Three independent reviewer agents were run against commit `99dfd45` (base `2135e35`), each read-only with separate scope:

- **Reviewer A — quantitative correctness**: benchmark v2 definitions/PIT universe, execution V1/V2, replay, no-lookahead, attribution math.
- **Reviewer B — accounting & history protection**: independent reconciliation, fees/ledger, P005, production DB hashes, migration safety.
- **Reviewer C — Web/AI/performance/UX**: new Web views/endpoints, AI acceptance honesty, tool cache/parallelism, security, visual/accessibility, test evidence.

All three reviewers found **no P0 data-integrity or history-protection violation**. Real 2026-12-30 numbers were independently reproduced from raw parquet + read-only SQLite. P1 findings were fixed locally and re-verified; P2 items were fixed or documented as honest limitations below. Production `paper.sqlite` / `forward.sqlite` hashes remained unchanged (`f98c2f7c…`, `0f963127…`), no migration was applied.

## Reviewer A findings

| ID | Finding | Resolution |
|---|---|---|
| A-P1-1 | B001 EW universe used current `stock_list` snapshot only; delisted names absent from it were dropped on historical dates (survivorship bias). | `_stock_universe` now merges `stock_list` with `delistings` list dates (5925 reference symbols incl. 341 delisted); 2026-12-30 B001 value unchanged (5576/5584 used, 8 missing). Added regression test with a delisted-only symbol. |
| A-P1-2 | Web derived attribution prepared only `[date, date]`; `standard_daily_return` was null with a misleading previous-close reason. | `web/services/attribution.py` prepares `[prev_trading_day, date]`; real P005 derived view now returns `standard_daily_return=-0.00073163` and reason `None`. |
| A-P1-3 | Benchmark accounts lacked `stored_nav`/`stored_daily_return`; Overview chart plotted placeholder 1.0 (0%) and placeholder count was 0. | `benchmark_check_for_paper_store` exposes stored fields for non-PAPER accounts; web benchmark view maps common fields; Overview replaces placeholder with matched return and reports placeholder count 2 for B001/B002; `/accounts/B002/performance` returns derived benchmark nav/status/placeholder. Verified on real data. |
| A-P2-1 | First-day deployed weight used close snapshot instead of open cost. | Fixed: deployed weight uses BUY effective notional (`0.98087845` for P005). |
| A-P2-2/13 | `cash_drag_vs_benchmark` sign differed first day vs later days. | First-day cash drag now negative consistent with later days. |
| A-P2-4 | Benchmark-account reconciliation compared cumulative nav to single-day return. | Fixed: independently compounded cumulative benchmark NAV across account dates; non-placeholder mismatch is an error. |
| A-P2-6 | Commission-min check only on BUY. | Added SELL commission-min invariant issue. |
| A-P2-7 | Doc mislabelled V1/effective execution notional as V2 raw-open basis. | Corrected docs and acceptance generator: V1/effective 6,841,860.56; V2 raw-open 6,838,432.20. |
| A-P2-11 | Pipeline computed attribution for benchmark accounts. | Pipeline now writes attribution for PAPER accounts only. |
| A-P2-3/5/8/9/10/12 | Availability semantics, replay config/order hardcoding, placeholder heuristic, calendar exception, aggregate initial capital on staggered dates, share rounding. | Not blocking; documented as limitations/assumptions in `ACCOUNTING_AUDIT.md` / `EXECUTION_MODEL.md` / `BENCHMARK.md` (replay uses frozen first-day config; no production rows affected; aggregate today all accounts share the date). |

## Reviewer B findings

| ID | Finding | Resolution |
|---|---|---|
| B-P1-1 | Future-dated rows flagged as errors; historical/range reconciliation false-fails in any multi-day DB; stored order fill not as-of. | All rebuild queries bounded `<= td`; later rows excluded with `LATER_ROWS_EXCLUDED` warning; order fill compared only on latest date; duplicate fill scoped to `(order_id, trading_date)` allowing legitimate cross-day partial fills. Test updated. |
| B-P1-2 | Zero results / unknown account / no NAV returned `valid=true` exit 0. | `UNKNOWN_ACCOUNT`, `INVALID_RANGE`, `NO_DATES`, `NO_NAV_ROW`, `NO_RESULTS` errors; vacuous valid requires non-empty results; verified `--date 2026-12-31 --account NOPE` exits 1. |
| B-P2-1 | Benchmark accounts warning-only on NAV mismatch; unreachable branch; `include_benchmark` ignored. | Core NAV/PnL/return identities applied to benchmark accounts; only preserved first-day placeholder is warning, other mismatch error; dead branch removed; `include_benchmark=False` honoured. |
| B-P2-2 | `paper audit --account A,B` ignored filter for execution audit. | `execution_audit` accepts `account_ids`; audit passes filter; CLI supports comma list. |
| B-P2-3 | Attribution check tolerance 0.5, vacuous sum, stale actual vs nav. | Tolerance 0.05; components required non-empty numeric; `ATTRIBUTION_VS_NAV` cross-check; residual plug disclosed. |
| B-P2-4 | Duplicate order fill false-positive on multi-day partial fills. | Scoped per order/date. |
| B-P2-5 | Blind spots: live positions table, orphan fees, fee counts, ledger final cash. | Added `POSITIONS_TABLE_REBUILD`, per-type fee ledger counts, `ORPHAN_FEE_LEDGER`, `LEDGER_CASH_FINAL`; remaining limits (cash settlement split, statutory schedule re-derivation, board-lot audit) documented. |
| B-P2-6 | Read-only CLI created writable default DB when missing. | `_paper_ro_store` raises `FileNotFoundError`; never creates DB. |
| B-P2-7 | Replay differences copied V2 levels instead of differences. | Original totals now include all keys; diff is true differences (only execution_notional −3,428.36 and execution-high −23 at zero others); acceptance JSON regenerated. |
| B-P2-8 | Doc inaccuracies (execution notional label, commission-min claim, missing REVIEW, "not rewritten"). | All corrected; this REVIEW file added; acceptance correction note clarified. |

## Reviewer C findings

| ID | Finding | Resolution |
|---|---|---|
| C-P1-1 | Published Q7 answer contained phantom account `paper_cn_alpha_500_001` from model-injected fake `TOOL_RESULT` text surviving in the resumed CLI session. | Service now detects injected `TOOL_RESULT` markers alongside a tool request and discards the runtime session, restarting the next round from a clean session with the real tool results. Acceptance script validates every cited account-id token against `paper.sqlite` accounts and writes `validation.unknown_account_ids`; acceptance re-run regenerated Q1–Q8 with zero unknown account ids (see `docs/acceptance/phase8_3_1_ai_acceptance.{md,json}`). |
| C-P1-2 | AI execution audit compared fills to `orders.reference_price` (prior/pre-open reference) and labelled it reference open, misreporting slippage in Q5. | Tool now reads raw `stock_bars.open` and reports `fill_vs_open_bps` (≈ +5 bps BUY) separately from `fill_vs_order_reference_bps` (clearly labelled pre-open gap, not slippage); caveat corrected; Q5 answer regenerated. |
| C-P2-1 | Trades audit badge always green when status non-empty. | Badge maps PASS→ok, WARNINGS/SYNTHETIC_DEMO→warn, else neutral; execution model fallback `—`. |
| C-P2-2 | Paper accounts accounting badge mixed scopes / green when unavailable. | Paper-only status aggregation: PASS→ok, FAIL→danger, SYNTHETIC_DEMO→warn, pending/unknown→neutral. |
| C-P2-3 | Overview/Account Detail showed WAITING/UNAVAILABLE as danger. | Only FAIL is danger; other non-PASS neutral; synthetic warn. |
| C-P2-4 | DEMO attribution components non-additive and marked mismatch. | DEMO components now additive to actual PnL with residual 0, `matches_actual_daily_pnl=true`, arithmetic/geometric excess computed; screenshot caption marks synthetic. |
| C-P2-5 | DEMO `/benchmark-check` empty while rows carry synthetic values. | DEMO benchmark view now exposes labelled `SYNTHETIC_DEMO` aggregate derived from synthetic demo accounts; test added. |
| C-P2-6 | Provenance strip showed `data_version` as cutoff and context type as source. | Data source shows mode/data source; cutoff shows `context.as_of` or `—`; data_version remains separately labelled. |
| C-P2-7 | Tool-result compaction could cut JSON mid-structure dropping rows. | Final fallback emits valid JSON wrapper; bulky `formulas`/`definitions` are dropped before list shrinking. Q2 rerun reduced tools to 2 and recovered P003/P004/P006/P005 rows; P007 detail row remains disclosed as truncated while all aggregate numbers are reported. |
| C-P2-8 | Cache-hit badge lost after reload. | `tool_calls` API returns top-level `cache_hit`. |
| C-P2-9 | Legacy V1 trades displayed theoretical execution price = effective price. | Web trade mapping returns `null` execution price/notional for V1; detail panel shows explicit V1 legacy note; V2 fields unchanged. |
| C-P2-10 | Structurally malformed tool request fell through as final answer; requests >4 silently dropped. | Malformed tool-request-like output now raises `MALFORMED_TOOL_REQUEST` error (not final); batch cap raised to 6 with prompt ≤3. |
| C-P2-11 | Doc claims (6/8 vs 7/8, p95, timing labels, regenerated answers). | Corrected in `PERFORMANCE.md`/`RESULTS.md`; acceptance answers regenerated from the fixed tools. |
| C-P2-12 | No automated tests for new web endpoints/services/UI. | Added backend tests for benchmark-check/execution-audit/reconciliation endpoints, V1 trade mapping, Overview strips and DEMO consistency; visual capture script remains the UI screenshot check. |
| C-P2-13 | Trades selected detail persisted across filter changes. | Selection resets when account/side/search/page changes. |

## Final re-verification

- Backend: `ruff check .` clean; `pytest -q` green (counts in `PHASE8_3_1_RESULTS.md`).
- Frontend: typecheck, lint (0 errors), Vitest 50 passed, production build, Playwright 28 passed.
- Real data acceptance: `scripts/phase83_1_data_acceptance.py` regenerated — benchmark READY, reconciliation PASS 9/9 0 errors / 9 preserved placeholders, V1/V2 economic diff 0.00, P005 1,005,581.59, production DB hashes unchanged.
- Real AI acceptance: 8 questions re-run through real Claude Code adapter after P1 fixes; all READY; account-id validation 0 unknown ids.
- Visual QA: screenshots recaptured after UI fixes; see `PHASE8_3_1_GALLERY.md` / `_capture_report.json`.
