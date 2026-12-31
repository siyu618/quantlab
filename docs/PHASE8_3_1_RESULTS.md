# Phase 8.3.1 Results — Paper Trading Integrity & AI Performance

Date: 2026-12-31. Branch: `phase8-3-1-trading-integrity` (based on `main` `2135e35`).
Production server on 8787 and production databases/accounts/predictions/old observations
were **not modified**; all real-data work was read-only/derived view. No broker/live
orders/timers; no production migration applied; historical ORIGINAL artifacts preserved.

## 1. Original problems and root causes (verified in code + real data)

1. **Benchmark P0**: `paper/pipeline.py::_update_benchmark_nav` forced `nav=1.0,
   daily_return=0.0` on the first day (`day == inception or not hist`) even though
   accounts bought at the open; later missing data fell back to 0.0; B001/B002 were
   placeholders (nav 1, daily_pnl 0) and all 7 paper `nav_history.benchmark_nav` rows
   stored `1.000000`. Overview `relative_csi500_return` subtracted 0 (equalled absolute
   return); AI/Web had raw index open/close only, no matched-interval benchmark/excess.
2. **Execution accounting P0**: legacy `THEORETICAL_OPEN` used `exec_price = open ×
   (1 ± 5 bps)` as `trades.price/notional`, embedded slippage in price, recorded slippage
   only informationally and excluded it from `total_cost`, with no version/reference/
   execution/effective separation. 23/210 fills above day high = theoretical open + 5 bps
   adverse slippage (22/23 open=high; 1 case 301322 open 31.29/high 31.30/effective
   31.3056). No data bug and no high/low clipping — but representation mixed market price
   and friction.
3. **Reconciliation P0**: only account-level `AccountService.reconcile`; no independent
   rebuild from raw trades/ledger/nav, no equity roll-forward, duplicate/future-row/
   benchmark checks, no unified Markdown/JSON/non-zero CLI.
4. **Attribution P1**: first day returned `NO_PRIOR_DAY` with residual = PnL; subsequent
   days lumped impact into `transaction_cost`; commission/stamp/transfer not separated;
   P005 report had 1,005,581.18 vs ledger 1,005,581.59 (0.41 CNY).
5. **AI performance P1**: baseline real acceptance (n=1): first visible 63.9 s, e2e 86.1 s
   with 10 tools/11 rounds; per-round CLI spawn, full 47-tool catalog, one tool/round, no
   tool result cache, no timing breakdown/progress details.

## 2. Code changes

- **New modules**: `paper/benchmark.py` (v2 B001/B002, statuses, formulas),
  `paper/execution_model.py` (V1/V2 fields, audit, isolated V1/V2 replay, copy-only
  migration), `paper/reconciliation.py` (independent reconciliation/audit/Markdown),
  `web/services/{benchmark,reconciliation,execution,attribution}.py` (read-only derived
  views), plus `scripts/{phase83_1_data_acceptance,phase83_1_ai_acceptance,benchmark_phase83_1}.py`.
- **Modified**: `paper/{broker,models,db,pipeline,account,attribution}.py`,
  `assistant/{tools,service}.py`, `web/services/{paper,overview,demo,factors}.py`,
  `web/routers/paper.py`, `cli.py` (`paper reconcile|audit|execution-audit|benchmark-check|execution-migrate`),
  frontend (Overview/Paper/Account Detail/Attribution/Trades/Assistant + i18n/styles),
  frontend tests/E2E capture.
- **No production rewrite**: derived v2 views are read-time; original stored rows keep
  ORIGINAL/legacy labels; new schema columns exist in new DBs; explicit copy migration
  only (`paper execution-migrate --dry-run/--apply --target-db`).

## 3. Benchmark fix before/after (2026-12-30 real data, read-only)

| Item | Before (ORIGINAL) | After (derived v2, read-only) |
|---|---|---|
| B002 nav/daily | 1.000000 / 0.000000 (placeholder) | matched open→close **+0.4216%** (nav 1.004216); standard close→close **−0.0732%** |
| B001 nav/daily | 1.000000 / 0.000000 | matched open→close **−1.3283%**; standard close→close **−1.6686%** |
| Paper `benchmark_nav` | 1.000000 | B002 matched nav 1.004216 (derived; original stored placeholder flagged) |
| Overview relative_csi500 | −0.5462% (= absolute, wrong) | arithmetic excess **−0.9678%**, geometric **−0.9637%**; matched benchmark +0.4216%; standard daily −0.0732% |

Per-account 2026-12-30 (first-day matched open→close; absolute / arithmetic excess / geometric):
P001 −1.0558% / −1.4774% / −1.4711%; P002 −1.6159% / −2.0375% / −2.0289%;
P003 **+0.5611% / +0.1395% / +0.1390%**; P004 −0.4216% / −0.8432% / −0.8396%;
P005 **+0.5582% / +0.1366% / +0.1361%**; P006 −0.4420% / −0.8636% / −0.8599%;
P007 −1.4073% / −1.8289% / −1.8212%. Only P003/P005 beat CSI500 on the matched first-day
interval; 7-account aggregate −0.5462% vs +0.4216% benchmark. B001 universe used
5,576/5,584 eligible open bars (8 missing excluded, never 0-filled). Non-trading day
2026-12-26 → `NOT_TRADING_DAY` null; pending 2026-12-31 → `MISSING_BENCHMARK_DATA` (no
fabricated settlement). Full definitions: `PHASE8_3_1_BENCHMARK.md`.

## 4. 210-trade audit

Orders/trades **210/210** (210 BUY, 0 SELL), 0 invariant issue rows, 0 duplicates, 0 fee/
lot/notional/direction mismatches. Costs: commission **2,052.62**, transfer **68.35**,
stamp **0.00**, slippage **3,428.36**, impact **0.00**; legacy `total_cost` **2,120.97**;
**`total_execution_cost` 5,549.33**; effective notional **6,841,860.56**; V2 execution
notional (raw-open basis) **6,838,432.20**.

## 5. 23 abnormal fills: explanation & fix

Theoretical open fill + adverse 5 bps: 22/23 cases have open=high so effective price
exceeds high by ≤0.5 bp; 1 case 301322 open 31.29/high 31.30/effective 31.3056; none below
low. High/low are audit-only and **never** used to clip fills. V2 separates
`execution_price = raw open` (inside [low, high], above-high count **0**) from
`effective_price` (adverse friction, above-high **23**); economics unchanged.

## 6. 7-account independent reconciliation & P005

All 9 accounts (7 PAPER + 2 benchmark) **PASS**: results 9, fail 0, errors 0, warnings 9
(preserved ORIGINAL benchmark placeholders surfaced by derived view). Checks include
cash+market_value=equity, previous_equity+daily_pnl=current_equity, cash rebuilt from raw
trades/ledger, position rebuild from trades/CA, per-trade fee/ledger consistency, NAV/
returns, duplicate order/trade/fee checks, no future-dated rows, PIT prediction dates,
attribution sum, benchmark interval/status; `paper audit` also checks cross-surface consistency (accounts/nav/dashboard/Web read service/trades vs ledger fees — all 5 pass on 2026-12-30). P005 exact ledger:
`1,000,000 − 980,878.45 − 294.28 − 9.78 − 0 + 986,764.10 = 1,005,581.59`
(recorded equal; old report 1,005,581.18 is 0.41 below ledger). Full audit:
`PHASE8_3_1_ACCOUNTING_AUDIT.md`.

## 7. First-day attribution regenerated

Generated programmatically (not manually copied) by `scripts/phase83_1_data_acceptance.py`
→ `docs/PHASE8_3_1_FIRST_DAY_ANALYSIS.md`. All 7 PAPER accounts status
`FIRST_DAY_OPEN_BUILD`, reconciliation matches, residual ~0.00. Aggregate mutually
exclusive components (CNY): overnight 0.00, **intraday open→close −32,684.88**,
commission −2,052.62, stamp 0.00, transfer −68.35, slippage −3,428.36, impact 0.00,
corporate action 0.00, delisting 0.00, residual 0.00; sum = **−38,234.21**. Loss is
85.5% market price move and 14.5% total execution cost (5.5% explicit fees, 9.0%
slippage). Benchmark-relative view separate (not added to PnL). P005: PnL +5,581.59,
intraday +6,375.50, commission −294.28, transfer −9.78, slippage −489.85, residual ~0,
absolute +0.5582%, benchmark +0.4216%, arithmetic excess +0.1366%, geometric +0.1361%.
The old acceptance doc carries a correction note and P005 row corrected to 1,005,581.59;
its historical ORIGINAL narrative is not rewritten as v2.

## 8. AI performance before/after & real acceptance

Baseline d5f59f0 (n=1): first tool 2.6 s, first visible 63.9 s, e2e 86.1 s (10 tools/11
rounds). Final real Claude Code 8-question acceptance after review fixes (n=8, all READY,
failure 0/8, unknown account ids 0; 38 tool calls, 25 rounds, 12 parallel batches;
external model): first runtime/progress event p50 **124 ms** / p95 270 ms; first tool p50
3.78 s / p95 4.78 s; first visible text p50 **3.20 s** / p95 43.42 s; end-to-end p50
**19.85 s** / p95 53.42 s (min 12.45 s, max 53.42 s); external model runtime is the
bottleneck (176.2 s recorded across 8; tool execution wall 25.8 s). Local: Quick Query p50
0.47–1.96 ms; tool cache warm `get_account_summary` 4.0 ms vs cold 2.31 s; overview warm
HTTP 1.8 ms vs cold ~6.4 s (first raw-bar derivation, cached). Goals: UI feedback <500 ms
and first progress <2 s achieved; simple query <10 s mixed (12.7–21.0 s real due model);
complex first useful <15 s mixed (median 3.2 s, p95 43.4 s, 7/8 ≤15 s); complete <45 s
mixed (median 19.9 s, 7/8 ≤45 s, p95 53.4 s). Full breakdown/limits:
`PHASE8_3_1_PERFORMANCE.md`; earlier-run table archived in git history.

**8 questions real AI answers** (`docs/acceptance/phase8_3_1_ai_acceptance.{md,json}`,
sanitized real tool calls + answers):
1. loss −38,234.21 explained (first-day open build + market move; exact reconciliation);
2. only P003/P005 beat CSI500 on matched open→close (+0.4216%); standard close→close
   −0.0732% disclosed; total execution cost 5,549.33 (explicit 2,120.97 + slippage
   3,428.36) reported separately;
3. excluding all execution costs = **−32,684.88 (−0.4669%)**; explicit-fees-only
   **−36,113.24 (−0.5159%)**; actual −38,234.21 (−0.5462%);
4. top loss contributors via attribution (aggregate tool; e.g., 600370 −3,660.71 from P007,
   603398 −2,836.52 from P006, 301295 −2,835.17 from P002; full list in acceptance doc);
5. 23 above high = 5 bps adverse slippage vs raw open (`fill_vs_open_bps` ≈ +5.01 bps;
   `orders.reference_price` explicitly distinguished as pre-open reference, not slippage);
   V2 execution price inside range;
6. no accounting anomalies (independent PASS; 9 preserved-placeholder warnings);
7. ~85.5% price move vs ~14.5% execution costs (5.5% explicit + 9.0% slippage);
8. **correctly concludes insufficient evidence** (0 valid realised forward returns, 1
   independent day, forward pending; historical `volatility_20` exploratory only; no
   single-day efficacy claim).
Acceptance validation checks every cited account-id token against `paper.sqlite`
(`validation.unknown_account_ids_in_answers = []` in the final run); the earlier phantom
`paper_cn_alpha_500_001` came from a model-injected fake `TOOL_RESULT` in a resumed CLI
session and is now prevented by resetting to a clean runtime session. One malformed tool
name (`quantlab_tool_requests` plural) in the earlier run was rejected as UNKNOWN_TOOL and
recovered; no security issue. Q2 still discloses one truncated detail row (P007) while
reporting all verified aggregates; compaction now preserves valid JSON.

## 9. Real vs synthetic test data

- **Real (read-only)**: production `paper.sqlite`, `forward.sqlite`, standardized
  `index_bars`/`stock_bars`/`stock_list`, production meta/data version
  `dv_5d0a2d11d41b`, 2026-12-30 210 trades, 7 PAPER accounts; used by data acceptance
  script, CLI verification, temp-copy FORWARD_PAPER screenshots 15–17, and real AI 8
  questions.
- **Synthetic TEST DATA**: `tests/phase7_helpers.py` stores for unit tests
  (`test_phase8_3_1_integrity.py`), DEMO in-memory service/screenshots 01–14 (clearly
  labelled `DEMO` / `SYNTHETIC_DEMO`, Mock runtime).

## 10. Data protection & hashes

- Production `paper.sqlite` SHA-256 `f98c2f7c136ba545c2125014464c9f5c9cb0ef31a6712958544a5dfaee927c6a`
  and `forward.sqlite` SHA-256 `0f96312770901ad00ebb42e237bd8a17d1677bd10ac8e1779a5724842bb5a700`
  identical before/after acceptance (`production_db_hash_unchanged=true`). Repeat-run
  benchmark/execution-audit/reconciliation deterministic (`repeat_run_identical=true`).
- Frozen predictions/accounts/prospective observations untouched; no migration applied;
  original 2026-12-30 daily observation payloads/nav/attribution rows untouched
  (`NO_PRIOR_DAY`/placeholder rows preserved; derived views labelled).
- `data/`/`artifacts/` not committed; temp copy servers used isolated `/tmp` dirs;
  production web 8787 untouched.

## 11. Test results (current)

- Backend `uv run pytest -q`: **630 passed, 2 skipped** (632 collected; baseline 597
  collected + 35 new Phase 8.3.1 tests; skips are live network tests). Final review adds
  benchmark continuity/as-of (4), integrated reconciliation gate/fault injection/recovery
  (13) and multi-day replay (5) tests — see `docs/PHASE8_3_1_FINAL_REVIEW.md`.
- `uv run ruff check .`: **clean**.
- Frontend `npm run typecheck`: pass; `npm run lint`: **0 errors / 86 warnings**;
  `npm test`: **50 passed** (11 files); `npm run build`: pass.
- Playwright `npx playwright test`: **28 passed** (14 existing + 14 assistant).
- Browser visual QA (`web/e2e/capture_phase831.mjs`): **17 unique screenshots, 0 errors,
  0 overflow, 46/46 assertions**, widths 390/1280/1440/1920, zh/en, light/dark, DEMO and
  FORWARD_PAPER.
- Final hardening (2026-12-31): authoritative benchmark continuity resolver, integrated
  independent reconciliation gate, safe recovery CLI, multi-day replay, final real AI
  acceptance (8/8 READY, 0 unknown account ids) — see `PHASE8_3_1_FINAL_REVIEW.md`.
- Real-data acceptance: benchmark READY, reconcile 9/9 PASS (0 errors, 9 preserved
  placeholder warnings, cross-surface all pass), replay V1/V2 economics identical,
  210-trade audit PASS, P005 exact, 8 real AI questions all READY with 0 unknown account
  ids in the regenerated acceptance run. Production DB hashes unchanged.
- Real V1/V2 replay verification: V1 replay equals ORIGINAL production totals exactly;
  V2 differences only execution_notional (−3,428.36) and execution-price-above-high
  (0 vs 23); cash/equity/NAV/PnL/fees/slippage differences all 0.00.

## 12. Independent review

See `docs/PHASE8_3_1_REVIEW.md` (Reviewer A quantitative correctness/no-lookahead/
benchmark/execution; Reviewer B accounting/fees/attribution/history protection; Reviewer
C Web/AI/UX/performance). Findings and resolutions recorded there; P0/P1 fixed and
re-verified.

## 13. Remaining issues / limitations

- **AI latency**: external model remains the bottleneck; p95 targets for first visible
  answer (<15 s) and complete complex analysis (<45 s) are not met (p95 43.4 s / 53.4 s);
  Q3/Q6/Q8 real simple prompts exceeded 10 s due model latency; sample n=8/one backend.
  Q2/P007 compare detail still truncates one row while aggregates are complete.
- **Benchmark semantics**: B001 is a gross price-return theoretical equal-weight proxy
  (no dividend reinvestment/costs; 8 missing bars excluded); B002 is local index level;
  first-day matched interval is open→close while standard daily is close→close — both
  always labelled. ORIGINAL benchmark placeholder rows are not migrated; only derived
  read-time view is correct. A persisted restatement/backfill requires owner approval.
- **Execution**: V2 fields are stored for new DBs only; ORIGINAL DB lacks new columns
  (dry-run migration available, not applied). Replay V1/V2 supports first-day initial cash
  only (multi-day requires prior-state snapshot; returns explicit UNSUPPORTED). V1/V2
  economics identical by design; only presentation/field separation changes. Opening
  auction volume/depth, exchange queue, calibrated impact and historical limit prices for
  2026-12-30 remain unavailable (theoretical assumptions only); no real fillability claim.
- **Reconciliation**: warnings 9 are preserved ORIGINAL placeholder rows; independent
  module is read-only and not wired to auto-migrate or mutate production; pipeline step 11
  still uses its existing blocker plus independent view exposed to Web/CLI.
- **Attribution**: first-day decomposition is exact when bars/trades available; missing
  bars → PARTIAL with residual retained; benchmark-relative split is explanatory, not
  additive, and not causal. Per-symbol top contributors from tools are account-scoped
  top lists (aggregated in tool output); not a full position-level portfolio attribution
  optimizer.
- **AI**: one Q8 malformed `quantlab_tool_requests` tool name remained an external-model
  quirk (safely rejected, model recovered); `tool_planning_ms` cannot be separated from
  external CLI time; real acceptance timing file predates wall-time patch (documented in
  performance doc); cache hits 0 in the 8 distinct questions (local warm benchmark proves
  cache).
- **Data**: 2026-12-31 incomplete; no settlement/benchmark fabricated; four 2026-12-30
  ex-date symbols still lack adj_factors (pre-existing P0 from Phase 8.3; out of scope
  for this phase and unchanged); all historical research EXPLORATORY.

## 14. Readiness for Phase 8.4

**Conditional yes for starting Phase 8.4 design/implementation on a new branch**, with
the above limitations explicitly carried forward: P0 benchmark/execution/reconciliation
fixes are implemented, independently reconciled on real 2026-12-30 data, and covered by
tests; P1 attribution and real AI acceptance are complete. Before any Phase 8.4 work that
depends on persisted corrected benchmark/accounting or production-wide restatement,
obtain explicit owner approval for the copy-migration/restatement plan; before declaring
AI latency targets met, re-measure cold/warm on the target model/backend with a larger
sample (external model dominates). Do not merge `main` until final owner review.
