# Phase 8 Review — Self-Review, Bugs Found & Fixes, Residual Risks

This document covers the original build self-review plus the independent technical
review and independent visual review of commit `5278b22` (both returned FIX REQUIRED
with no P0; findings and fixes are in §1a/§1b below). Every item was verified through
real execution: API against production read-only data, real-Chrome QA
screenshots/scans, unit/integration/E2E tests, and benchmarking. Fixes were
re-tested and all 39 screenshots regenerated.

## 1. Bugs found and fixed during build/QA

| # | Area | Finding | Fix | Verification |
|---|---|---|---|---|
| 1 | Runtime export (Phase 7.1 bug) | `forward_evaluations` = 9 counted all evaluation rows incl. 9 legacy `INSUFFICIENT_DATA`; could imply valid realised returns | Added `count_forward_outcomes`; split into 9 metrics; valid return requires TRUE_PROSPECTIVE + EVALUATED + finite plausible return + no duplicates; legacy/backfilled/invalid excluded | Unit tests (7 scenarios), production numbers 0 valid; runtime export 26 items; `runtime verify` ok |
| 2 | SQLite read-only | `read_only_uri` must not use `immutable=1` when unmerged WAL exists, and must not create sidecars when WAL empty | WAL-size check: `mode=ro&immutable=1` only when WAL absent/empty; plain `mode=ro` otherwise; `PRAGMA query_only=ON`; snapshot read transactions | `test_wal_readonly_semantics`, `test_concurrent_reader_writer_snapshot`; production hashes unchanged |
| 3 | API header mismatch | Backend read `X-Replay-Window`, frontend/tests send `X-QuantLab-Replay-Window`; 250d silently resolved to 60d | Accept `X-QuantLab-Replay-Window` first (fallback `X-Replay-Window`), query `replay_window` | Tests for 60d/250d isolation; replay 250d (`range=ALL`) measured and screenshotted |
| 4 | Overview aggregation | Sum included only accounts with NAV rows; mixed pending+active wrongly dropped pending accounts' initial capital | Sum latest `nav_history.total_equity` when available else recorded `accounts.total_equity`; benchmarks always excluded | Synthetic test 2 tradable + 2 benchmarks → ¥2,020,000 (not ¥1,020,000); production ¥7,000,000 |
| 5 | Overview/serializers | DEMO responses from generic envelope lacked `synthetic_demo` on meta endpoint | `envelope()` adds `synthetic_demo` + `demo_label` for DEMO | Demo contract test checks every endpoint |
| 6 | Forward page | Escape did not close command palette; search palette needed mount wait in tests | Added Escape handler (container + window listener) | Playwright search test closes palette with Escape |
| 7 | Live smoke | `get_account` queried `track_a_eval.account_id` (column absent) → 500 | Count `track_a_eval` rows without nonexistent column | Live API smoke + tests |
| 8 | Live smoke | Backup verification assumed `manifest.files` list of dicts; legacy manifest is a dict → AttributeError | Handle legacy mapping; hash-verify new manifests; flag legacy format | Backups endpoint + tests; legacy backup preserved/flagged |
| 9 | Live smoke | `_risk_latest` treated `sqlite3.Row` as dict → AttributeError | Convert rows to dict | Accounts/overview live + tests |
| 10 | Operations overview | Health section objects rendered as `[object Object]` | Backend maps section → state string for overview card | Screenshot re-capture; API check |
| 11 | Backups ordering | Legacy timestamp `20261229T232731Z` sorted above ISO `2026-12-30T…`, showing legacy backup as "latest/invalid" | Normalize legacy timestamp to ISO for sorting/display | Overview latest now real Phase 7.1 backup valid |
| 12 | Papers detail | KaTeX display-mode mangled prose-mixed formulas (`FormationreturnR…`) | LaTeX detection (`\command`, `\frac`, etc.); KaTeX only for LaTeX; exact text block otherwise | Real paper screenshot re-check; DEMO KaTeX `.katex` E2E |
| 13 | Alpha library | Families showed raw registry categories (`liquidity`, `momentum_reversal`); table too wide | Use research metric `family` (Liquidity, Momentum, Reversal, Volatility, Size, Volume, Price-Volume, Technical, Share Structure, Price, Risk Filter) with category fallback; compact ID+name cell | Live API families list; screenshot |
| 14 | Alpha library | Phase 6 alphas without primary signal needed pending-confirmation; DEMO selection object missed `primary_metric` key | `_alpha_primary` / DEMO include full pending object with `primary_metric: null` | Demo + real API tests: 18/18 PENDING_CONFIRMATION |
| 15 | Positions | Industry text wrapped vertically (rows ~100 px) | Name/industry max width + ellipsis + title | Screenshot rows compact |
| 16 | Data center | KPI date range overflowed; date cells wrapped | Two-line range, break-all version, nowrap date columns with widths | Screenshot + overflow scan 0 |
| 17 | Research ledger | 274 px horizontal page overflow from unwrapped family table | `overflow-auto` wrapper | Overflow scan 0 |
| 18 | Experiments | Rows too tall; window/strategy wrapped; core columns pushed off | Fixed widths + nowrap; trimmed secondary columns from default table (all fields on detail) | Screenshot + overflow scan 0 |
| 19 | Topbar responsive | Extra spacer + too many fixed items caused crowding at 1440, overflow at 1280 (42–96 px) and mobile 390 (88–142 px) | Responsive breakpoints (<640 hide breadcrumb; full context ≥1420; compact date 1280–1419; responsive search/buttons; select width cap) | Overflow scan 0 across 1440/1920/1280/1440-dark/1440-en/390 |
| 20 | Pipeline | Step detail panel empty initially | Default to current step (failed/blocked/running/last success) | Screenshot |
| 21 | Attribution | Defaulted to benchmark B001 (empty decomposition) | Default to first tradable PAPER account; B001 selectable | API check; replay attribution screenshot |
| 22 | Demo overview | Sub-label hard-coded "7 × ¥1,000,000" in DEMO (2 accounts) | Use backend `aggregation_method` (mode-accurate) | Demo screenshot |
| 23 | Cache endpoint/test | Added `/api/v1/meta/cache` + source-signature invalidation test (initially touched log file without asserting miss; fixed) | Assert miss increments after source mtime change | `test_cache_keys_invalidation_and_stats` |
| 24 | Tests/typing | Vitest 2 bundled Vite 5 conflicted with Vite 6 types; `tsc -b` on non-composite config; wrong default/named imports; unused `@ts-expect-error` after fix | Upgraded Vitest to 3, `tsc --noEmit`, corrected imports, cleanup | Typecheck/build clean |
| 25 | E2E test hygiene | localStorage init script reset language on every navigation; banner locator matched hidden `<option>`; Ctrl/Meta+K fired before mount | Only seed defaults if unset; target visible banner text; wait for mount | 9/9 initial Playwright → **13/13** after round-3 additions |

## 1a. Independent technical review (5278b22) — fixes

| Review item | Fix | Verification |
|---|---|---|
| **P1-1** `/health` + `/operations/overview` touched production backup sidecar mtimes via `verify_backup` plain `mode=ro` | `backup.verify_backup(..., verify_sqlite=False)` hash-only manifest path (`verification_mode: hash_only_manifest`, `sqlite_opened: False`), health uses it; `_ro_connect` uses WAL-aware `read_only_uri`; manifest paths containment-checked; response exposes `verification_mode` | Unit regression patches `_ro_connect` to raise, ages backup mtimes, calls health/overview/backups and asserts file/sidecar mtimes + SHA unchanged; real production integration snapshots `artifacts/backups` (size, mtime_ns, sha256) before/after and asserts unchanged. **Honest caveat:** an earlier pre-fix build's health call did touch a production backup `-shm` mtime; after the fix production DBs remain byte-identical and backup files/sidecars are no longer opened or touched (verified after fix). |
| **P1-2** positions CSV lacked BOM + formula-injection guard | `to_csv` prefixes UTF-8 BOM and uses `csv_safe_cell` (prefix `'` for cells starting `= + - @ tab CR`, numeric strings preserved); router validates account id in CSV path; response exposes `X-Export-Row-Cap`/`X-Export-Rows`/`X-Export-Truncated` | HTTP unit test with `=HYPERLINK(...)` name asserts BOM + `'=HYPERLINK`; Playwright E2E clicks Export CSV in DEMO and checks real downloaded bytes BOM/header + inline status |
| **P2-1** `/api/docs` + `/api/redoc` broken under CSP/external CDNs | Built-in docs disabled; local self-contained `/api/docs` HTML index (inline CSS, escaped, no scripts/CDN); `/api/redoc` → 307 `/api/docs`; Settings About link stays `/api/docs` | Unit + E2E: `/api/docs` 200 contains endpoints and no CDN/`<script`; `/api/redoc` redirect; popup from Settings renders local docs |
| **P2-2** missing i18n keys + dead branches | Added `alpha.primary`, `alpha.layer`, `overview.relative_csi500_return`, etc.; removed `'x' in {} ? …` dead branches; Vitest used-key parity test scans all `t('...')` literals and dead-branch marker | Vitest i18n tests (key parity + static used keys + no dead branch) |
| **P2-3** `RUNTIME_EXPORT.md` stale 22 items | Updated to 26 required items + observed production export | Doc verification + runtime tests |
| **P2-4** `PHASE8_RESULTS.md` claimed 2026-12-29 daily run `COMPLETED_WITH_WARNINGS` | Corrected to observed API/DB `COMPLETED` (17/17 steps); 2026-12-30 `WAITING_FOR_DATA` | Real integration asserts run statuses; docs corrected |
| **P2-5** URL persistence overstated | Implemented URL params for ForwardPage (`tab`, `provenance`, `strategy`, `status`, `q`, `offset`, `obs`), AccountDetail (`tab`, `range`), Operations logs (`level`, `component`, `q`, `log_offset`) + existing pages | E2E reload/deep-link test asserts Forward observations tab/drawer and AccountDetail range/tab persist; docs updated |
| **P2-6** `--dev` CORS env dead code | `create_app` uses `_env_config()` consuming `QUANTLAB_WEB_DEV_ORIGINS` (explicit loopback defaults) and env data/artifacts/mode/window/frontend; CORS off in production, never wildcard | Unit test explicit origin allowed, evil origin no ACAO; env config test |
| **P2-7** ops logs shared across modes | `_infer_log_mode` (explicit mode aliases + run-id prefixes) filters logs/trace to active mode, retains UNKNOWN global telemetry, tags `record_mode`, reports `mode_filter`/`filtered_out_by_mode`/`total_records_in_file`; UI notes filtered count | Unit + real integration: forward logs do not leak replay runs; replay logs >0 |
| **P2-8** `latest_evaluation_state_by_strategy` all null | Fallback to observation `lifecycle_status` when no attempt/evaluation row | Unit asserts `{"s1":"PENDING","s2":"WAITING_FOR_DATA"}`; real integration all PENDING |
| **P2-9** bars `available_range` was filtered date | Stock/index bars return `available_range` (full dataset) + `filtered_range` | Unit test with filtered dates |
| **P2-10** unknown API path `data_mode: null` | SPA catch-all returns `_error_response` for `/api/*` with mode/window envelope | Unit test `/api/v1/nope` 404 with `FORWARD_PAPER`, replay window, DEMO |
| **P2-11** absolute `/Users/...` paths in Phase 8 docs/skill | Replaced with `$HOME/quantlab` in `PHASE8_RESULTS`, `WEB_USER_GUIDE`, `WEB_PERFORMANCE`, `RUNTIME_EXPORT`, skill, test docstring (0 remaining in Phase 8 docs/skill) | grep check |
| **P2-12** metadata-derived IDs in filesystem paths | Containment helpers for papers (comparison/understanding/formulas/document/local_file) and experiments (backtest dir, artifact files, nav); resolve + `relative_to` base checks, reject traversal/NUL/separator | Unit traversal test for paper ids and experiment run ids |
| **P2-13** Settings colour-convention preview cosmetic bug | Preview cards use static per-option colour classes independent of selection; added `data-testid`s | Vitest + E2E assert preview classes stay fixed after toggling convention |
| **P2-14** gallery embedded 17/39 | `PHASE8_GALLERY.md` rewritten to embed all 39 regenerated screenshots | Count check: 39 images, 39 embeddings |

## 1b. Independent visual review (5278b22) — fixes

| Review item | Fix | Verification |
|---|---|---|
| **P1-1** positions CSV requested `limit=10000` → 422 silent failure | Backend CSV ignores JSON pagination and enforces explicit 10,000-row cap with `X-Export-*` headers; frontend no longer sends `limit=10000`, shows inline exported/truncated/error alert | E2E real download test (BOM + header) + unit HTTP CSV tests |
| **P1-2** pending accounts showed `0.00%`/`+100.00%`/`¥0.00` risk & attribution | Pending/no-NAV accounts now return null risk metrics (`pending_start`, `metrics_status`), `NO_PRIOR_DAY` attribution null PnL/components/residual/reconciliation (`decomposition_available=false`); RiskTab/Actions choose paper account default, unsigned drawdowns, pending note; AttributionTab DASH + localized labels; formatters normalize `-0.00` and drop `+` on unsigned ratios | Unit pending risk/attribution tests; real integration pending assertions; screenshots `paper-risk-forward`, `paper-attribution-forward`, `account-detail-forward` |
| **P1-3** KPI collisions at 1440/1280 + topbar collapse | 8-col strips collapse to 4×2 below 1321 px (7-col overview below 1321 px); `.kpi-value` responsive font-size 22/15.5/14 px + ellipsis safety; long IDs wrap (data version, backup id); topbar full info ≥1420, compact with label at xl, tighter gaps fix EN 1440 overflow | Responsive scan 1280/1440/1920: no KPI overlap/truncation (except fixed long-ID wrap now fits); EN overflow 0; screenshots |
| **P1-4** Papers table broken layout / clipped replication / sliced row | Columns consolidated (title+authors stacked, journal/year/market stacked, comparison+linked), fixed widths/ellipsis/tooltips, replication badge single-line 9.5px, removed maxHeight clip at 6 rows | Screenshot `papers.png` at 1440 shows all columns incl. replication/comparison, rows ≤76 px, no partial row |
| **P1-5** Research Studies clipped updated, 81px rows | Fixed column widths, nowrap, compact updated `MM-DD HH:mm` with full tooltip, single-line title truncate | Screenshot `research-studies.png`; row ~31 px; updated visible |
| **P1-6** Parity regression table unreadable | Replaced 8-col table with per-regression cards (id/status/window/divergent, full-width scope, compact `L1–L10` passed `compactLevels`, localized note); before/after table nowrap fits; levels localized | Screenshot `operations-parity.png` + full page; no clipping/tall rows |
| **P1-7** Factor quantile labels `Q`/`Qnull`, 5 bars for 10 rows | Backend maps real `quantile` field (fallback `group`) to `group`+`label` (`Q1..Q10`), returns `h5_g10` before `h5_g5`; UI selects 10-group default, renders all 10 bars `Q1..Q10`, 5/10 toggle, formatted table | Unit API test asserts 10 groups + labels; screenshot `factor-detail`; formatter unit tests |
| **P1-8** pervasive untranslated English in zh UI | Localized Risk/Attribution labels/actions/severity/caveats, Scheduler notes/doctor checks/statuses, Parity scope/engines/regressions/levels/root causes/disclosures (bilingual config fields), Backups notes/formats, Data Center/Health keys/reasons/checkpoint flags, Forward separation/proof legends/insights, Factor notes; added `lib/localize.ts` + `localizeReason`; canonical codes kept (titles/tooltips) | Vitest localize + used-key tests; zh scan: remaining long English runs are only data content (study/paper titles, factor registry description, demo synthetic text) and one demo comparison note; visual check |
| **P1-9** Trades/Accounts/Experiments table clipping/density | Trades: 2-line compact ID/order + date/time cells, single-line date, all 13 columns incl. 总费用 fit at 1440 (~44px rows); Accounts: removed non-required cash/market-value columns, tightened widths incl. 现金比例 visible; Experiments: middle-truncated run IDs + all columns fit; long names tooltips | Screenshots `paper-trades`, `paper-accounts`, `experiments`; resp scan |
| **P2** 19 visual polish items | KPI sub-copy/locale compact money; ledger diff formatting; attribution `-0`/table fit; account preview compact; order status `REJECTED`→已拒绝 separate from 已证伪; factor detail dedupe/raw-JSON disclosure/p-values/drawdown; compare heatmap NaN fix/contrast/labels/tooltips/compact N/A panels/distinct colors; experiment compare metric formatting/null/params/breadcrumb; Settings preview; scheduler log tail scroll; backups summary + wording; data failures compact list/dedupe/status localization; research KPI sub-captions/ledger/budget self-start; command-palette zh ranking (reversal factors first) + group labels; overview replay range disable/hint; mobile overflow fixes; papers detail capability-gap dash + formula scroll; forward replay note | Verified in final scans: 4 responsive breakpoints overflow 0, no KPI overlap/truncation, no console errors on functional pages; E2E 13/13; screenshots 39/39 overflow 0 |

## 1c. Round-2 independent visual review (PASS, 13 residual P2s) — final polish

Round-2 review of `25a78b2` returned PASS (P0=0, remaining P1=0, prior P1 9/9
fixed; 13 residual P2s). Final polish batch fixed R1–R9 (plus small R11/R12/R13
items):

| Item | Fix | Verification |
|---|---|---|
| **R1** Experiments 成交量 clipped at 1440/1280 | Compact headers/combined window+data-version cell, short layer badges (full in title), shorter run-ID middle ellipsis, `table-fixed` layout | DOM: inner scroll 0 at 1440 and 1280 zh/en; screenshot `experiments.png` shows 产物/成交数 and all metrics |
| **R2** Data Center Datasets 更新时间 clipped | Combined rows/files + date-range cells, short localized headers, localized group badges and zh dataset names; fixed layout | DOM scroll 0 at 1440/1280 zh/en; screenshot `data-center.png` |
| **R3** Research ledger last col + EN Papers clipped | Ledger family table → 2 columns with stats subline; Papers shortened headers both locales + fixed layout | DOM scroll 0 at 1440/1280 zh/en for both |
| **R4** Papers ID/样本期 over-truncated | Middle-ellipsis IDs keeping start/end, compact period `1963-07→2000-12`, 2-line journal, localized short extraction badges | Screenshot `papers.png`; readable IDs/periods |
| **R5** Research KPI subs English in zh | zh `已支持/已证伪/证据不足`; EN keeps codes | Screenshot `research-studies.png`/`research.png` |
| **R6** Compare subtitle EN + 51-row page | `localizeKnown` subtitle; backend `parameter_all` + `differs`; default `仅显示差异 (N)` / `显示全部 (M)` toggle | Similar-run pair default 1 row (h 1979) vs 100 all; E2E asserts both buttons; screenshot |
| **R7** Paper detail capability gaps raw dict | `GapList` renders localized field labels (`缺失能力/说明/...`) + flattened values, no JSON braces | Screenshot `paper-detail.png` |
| **R8** Risk industry axis overlap/blank cards | Top % axis (3 ticks), truncated y labels, self-start compact cards, alert scroll fade | Screenshot `risk-replay.png`; no label overlap |
| **R9** Accounts cash_ratio 100% vs Risk — | PENDING_START/no-NAV accounts return null cash_ratio/turnover/max_drawdown/returns with `metrics_pending=true`; factual cash/equity/holdings stay real; hint updated | Unit + real integration assertions; screenshot `accounts-fwd` shows `—` for pending ratios (consistent with Risk); documented in `PHASE8_DATA_MAPPING.md` |
| **Extras** | Mobile panel headers stack cleanly; Factor detail rolling-IC N/A compact; Data Quality validation badges localized (`通过（有警告）`/`失败`, raw enum title); dataset group chips localized | Scans/screenshot `mobile-overview.png` |

**Remaining disclosed P2s (not blocking):** Backups page whitespace below its
2-row table (P2-R10); Accounts table at 1280 uses inner horizontal scroll for 13
columns (all visible at 1440); source-language research/paper/factor data text,
vendor gap messages and raw scheduler log lines; Chrome-only E2E; 70
non-blocking lint warnings (0 errors). Screenshots were recaptured after the final
code commit so `operations.png`/`system-health.png` show the matching
`code_version`; all 39 embedded in `PHASE8_GALLERY.md`.

## 1d. Post-merge Health page fixes (user-reported)

| Issue | Root cause | Fix | Verification |
|---|---|---|---|
| 交易日历 card showed `最新日期 2027-12-31` and `日历校验 — / 交易日数 — / 最晚日期 —` | `operations.health()` built `health_areas.trade_calendar` from readiness dataset only and omitted readiness `calendar` | Include `calendar: readiness.get("calendar")`; HealthView renders clear localized card: 日历覆盖至 / 日历起始 / 交易日总数 / 2026 最后交易日 / 2027 首个交易日 / 日历校验 (正常/异常 + issues) + horizon note; no duplicate 最新/最晚 labels | Unit test with synthetic readiness calendar; live Playwright checks all six labels/values on production (`2027-12-31`, `1990-12-19`, `9040`, `2026-12-31`, `2027-01-04`, `正常`) |
| Topbar green `数据已就绪` while state WAITING and data partial | Freshness only mapped FAILED/BLOCKED/DEGRADED and otherwise treated `tradeDate == today` as fresh; WAITING not handled | `lib/freshness.ts` state mapping: HEALTHY + data HEALTHY → 数据已就绪; WAITING/WAITING_FOR_DATA/WAITING_FOR_PROVIDER → 等待数据发布; DEGRADED/PARTIAL/STALE → 部分降级; FAILED → 数据异常; BLOCKED → 数据阻塞; UNKNOWN → 状态未知. Never infers fresh from missing state/date equality | 10-case Vitest freshness mapping test; E2E DEMO shows 等待数据发布; live production `/` and `/health` topbar show 等待数据发布 (not 数据已就绪) |
| Topbar latest date 2026-12-30 during partial stock update (index still 12-29) | `base_envelope.latest_trading_day` used `latest_stock_date` | `WorkspaceContext.latest_complete_trading_day()` = min(stock, index); used by base envelope, meta context (`as_of`), topbar, Health data card/metrics. Actual partial dates remain visible: Health stock card shows actual 2026-12-30, index 2026-12-29, data card shows complete 2026-12-29 + actual stock/index latest; readiness item stays WAITING | Unit partial-update test (index lags → latest_trading_day = min, stock/index actual retained); live Playwright: topbar 2026-12-29, data card 最新完整交易日 2026-12-29 / 股票日线最新 2026-12-30 / 指数日线最新 2026-12-29, stock actual 2026-12-30, index actual 2026-12-29 |
| Timestamps naive/UTC display | `fmtDateTime` parsed naive strings as browser-local | `parseInstant` normalizes naive timestamps as UTC (`Z`), preserves explicit offsets; fmtDateTime/fmtTime convert to Asia/Shanghai | Vitest for `Z`, naive `T`, naive space, `+00:00`, `+08:00`, next-day rollover; live Playwright compares Health `generated_at` and topbar `data_updated_at` to CST values |

Note: an external production data update job (`/tmp/p71_finish_stock_bars.py`) was running concurrently; this task made no production data writes and only read via the read-only web server. Its partial stock_bars update is exactly what exposed the complete-day inconsistency; live checks were performed while state was WAITING with stock_bars 2026-12-30 and index_bars 2026-12-29. `docs/screenshots/phase8/system-health.png` was refreshed from the fixed build.

## 2. Requirements self-audit

| Requirement | Status | Evidence |
|---|---|---|
| Read-only by construction, production untouched | PASS | 405 on writes; hash invariance tests + production SHA-256 identical before/after |
| No fabrication, null ≠ 0 | PASS | Formatter tests; pending accounts/forward show `—`; real 0 shown as 0 (0 valid returns); N/A panels with reasons |
| Data mode isolation | PASS | Tests for missing/replay/250d + DEMO with nonexistent dirs; UI banners; URL/session persistence |
| Forward counting fix | PASS | Split metrics, tests, runtime export regenerated+verified, UI uses same function |
| Phase 6 primary-factor pending | PASS | 18/18 PENDING_CONFIRMATION; `primary_metric=null`; UI warning |
| Every page functional | PASS | 55 route/mode smoke checks 0 errors; E2E 13/13; Scan 51 routes × zh/en/dark/responsive |
| Filters preserved on refresh | PASS | URL query params throughout (verified manually + E2E deep links) |
| CSV export | PASS | Positions backend CSV + formula-injection guard; download tested via API test |
| Security (XSS/path/traversal/CORS/bind) | PASS | Sanitizer tests, controlled PDF test, traversal test, 405, CSP headers, loopback bind, no wildcard CORS |
| Caching & invalidation | PASS | Fingerprint with WAL sidecars + tests; `/meta/cache` stats |
| Concurrency / daily settlement | PASS | WAL snapshot reader + writer commit test; short-lived read-only connections |
| Performance targets | PASS (with disclosed cold slow paths) | `WEB_PERFORMANCE.md` |
| Tests not weakened | PASS | Baseline 541 passed/1 skipped → 562 passed/2 skipped (564 collected); existing runtime tests updated for fixed contract + strengthened |
| Docs complete | PASS | All listed docs + README/AGENTS/CLAUDE/skills |
| Screenshots sanitised & labelled | PASS | 39 PNGs: HISTORICAL_REPLAY / DEMO / real empty / metadata-only; no raw bars/holdings/predictions |

## 3. Residual risks and honest limitations

1. **Cold health scan latency:** first `/operations/overview` call ~3.3 s (existing
   `collect_health`). Cached 20 s; header avoids it. A future improvement could
   pre-warm or make health streaming; documented rather than hidden.
2. **Cold data-overview storage walk:** ~1.0 s for filesystem size; cached 300 s.
3. **Global search fans out** across 11 domains per query (~85 ms warm); fine for
   local single user; a unified index could be added later.
4. **Tables with many columns** (e.g. factor table lifecycle, papers at 1280 px)
   may use inner horizontal scroll; all key fields are visible with tooltips and
   the default 1440/1920 layouts show the required columns (papers comparison/
   replication now visible at 1440).
5. **Parity data is a documented transcription** (`configs/web/parity_reference.json`
   from `docs/EXECUTION_PARITY.md`) because raw temporary parity JSONs were not
   committed; it is labelled as such and 250d after-fix full replay / legacy engine
   parity are marked NOT_RUN/NOT_FULL_PARITY.
6. **Restore drill** is shown only if persisted in the backup dir; production drill
   evidence is referenced from docs and not re-executed by the web server.
7. **DEMO dataset** is synthetic and deterministic in-memory; it is not a test of
   real market data correctness.
8. **Frontend lint warnings** (70) are unused-variable/hook-dependency warnings;
   zero errors; no runtime impact identified in the tested pages.
9. **Review independence / cross-browser testing:** an independent technical
   review and an independent visual review of 5278b22 both reported findings
   (P0=0; technical P1=2/P2=14; visual P1=9/P2=19), all fixed and re-verified here.
   Only Chrome (desktop engine) was exercised with Playwright; Safari/Firefox not
   tested. Mobile is tested at 390×844 responsive layout, not a native app.
10. **Production forward realised returns remain PENDING** — by external data
    timing; the workspace intentionally shows 0 valid realised returns and `—`
    returns, never synthetic forward results.
11. **Backup sidecar history:** an earlier pre-fix build's `/health` call opened the
    backup SQLite snapshot and touched a production backup `-shm` mtime (found by
    the technical review). The fix switches web health/backups to hash-only manifest
    verification; regression tests and the real integration test assert backup
    file/sidecar mtimes and SHA-256 no longer change, and production primary DB
    hashes stayed identical throughout.
12. **Localized data prose:** study titles, paper titles/abstracts/evidence text,
    factor registry English descriptions and raw scheduler log lines remain in
    their source language (data/canonical content, not UI chrome); UI labels,
    explanations, reasons, statuses and headings are localized in zh with full en
    coverage.
