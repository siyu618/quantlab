# Phase 8 Review — Self-Review, Bugs Found & Fixes, Residual Risks

This is a self-review of the Phase 8 implementation (no external human reviewer was
available in this session). Every item below was found through real execution:
running the API against production read-only data, running browser QA screenshots,
unit/integration/E2E tests, and benchmarking. Fixes were re-tested/re-captured.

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
| 25 | E2E test hygiene | localStorage init script reset language on every navigation; banner locator matched hidden `<option>`; Ctrl/Meta+K fired before mount | Only seed defaults if unset; target visible banner text; wait for mount | 9/9 Playwright passed |

## 2. Requirements self-audit

| Requirement | Status | Evidence |
|---|---|---|
| Read-only by construction, production untouched | PASS | 405 on writes; hash invariance tests + production SHA-256 identical before/after |
| No fabrication, null ≠ 0 | PASS | Formatter tests; pending accounts/forward show `—`; real 0 shown as 0 (0 valid returns); N/A panels with reasons |
| Data mode isolation | PASS | Tests for missing/replay/250d + DEMO with nonexistent dirs; UI banners; URL/session persistence |
| Forward counting fix | PASS | Split metrics, tests, runtime export regenerated+verified, UI uses same function |
| Phase 6 primary-factor pending | PASS | 18/18 PENDING_CONFIRMATION; `primary_metric=null`; UI warning |
| Every page functional | PASS | 55 route/mode smoke checks 0 errors; E2E 9/9 |
| Filters preserved on refresh | PASS | URL query params throughout (verified manually + E2E deep links) |
| CSV export | PASS | Positions backend CSV + formula-injection guard; download tested via API test |
| Security (XSS/path/traversal/CORS/bind) | PASS | Sanitizer tests, controlled PDF test, traversal test, 405, CSP headers, loopback bind, no wildcard CORS |
| Caching & invalidation | PASS | Fingerprint with WAL sidecars + tests; `/meta/cache` stats |
| Concurrency / daily settlement | PASS | WAL snapshot reader + writer commit test; short-lived read-only connections |
| Performance targets | PASS (with disclosed cold slow paths) | `WEB_PERFORMANCE.md` |
| Tests not weakened | PASS | Baseline 541 passed/1 skipped → 554 passed/2 skipped; existing runtime tests updated for fixed contract + strengthened |
| Docs complete | PASS | All listed docs + README/AGENTS/CLAUDE/skills |
| Screenshots sanitised & labelled | PASS | 39 PNGs: HISTORICAL_REPLAY / DEMO / real empty / metadata-only; no raw bars/holdings/predictions |

## 3. Residual risks and honest limitations

1. **Cold health scan latency:** first `/operations/overview` call ~3.3 s (existing
   `collect_health`). Cached 20 s; header avoids it. A future improvement could
   pre-warm or make health streaming; documented rather than hidden.
2. **Cold data-overview storage walk:** ~1.0 s for filesystem size; cached 300 s.
3. **Global search fans out** across 11 domains per query (~85 ms warm); fine for
   local single user; a unified index could be added later.
4. **Factor table horizontal scroll** at 1440 for lifecycle column; all key fields
   visible; compare/detail show everything.
5. **Parity data is a documented transcription** (`configs/web/parity_reference.json`
   from `docs/EXECUTION_PARITY.md`) because raw temporary parity JSONs were not
   committed; it is labelled as such and 250d after-fix full replay / legacy engine
   parity are marked NOT_RUN/NOT_FULL_PARITY.
6. **Restore drill** is shown only if persisted in the backup dir; production drill
   evidence is referenced from docs and not re-executed by the web server.
7. **DEMO dataset** is synthetic and deterministic in-memory; it is not a test of
   real market data correctness.
8. **Frontend lint warnings** (67) are unused-variable/hook-dependency warnings;
   zero errors; no runtime impact identified in the tested pages.
9. **Independent human review / cross-browser testing:** only Chrome (desktop
   engine) was exercised with Playwright; Safari/Firefox not tested. Mobile is
   tested at 390×844 basic responsive layout, not a native mobile app.
10. **Production forward realised returns remain PENDING** — by external data
    timing; the workspace intentionally shows 0 valid realised returns and `—`
    returns, never synthetic forward results.
