# Phase 8.4.1 — Implementation Self-Review (NOT independent acceptance)

This document is the implementer's self-check. It is **not** an independent review
and does **not** contain fabricated independent acceptance or Agent A/B/C results.
Fresh independent acceptance sessions remain for the coordinator.

## Scope compliance

- Baseline first: protocol committed `c7fe52a`; baseline executed and committed
  `16ce59e` before any platform code/Skill change (confirmed by git history).
- No task-specific business logic: all new code is generic expressions/Spec V2/
  wrapper/CLI; no low-vol/reversal branches. `git diff --stat` for new modules.
- No new registry: experiment records extend existing Run Manifest + V2 engine
  registry; workspace files live under `artifacts/research/<id>/`.
- No Web/frontend changes (frontend untouched); no paper/forward/data writes; no
  broker/timers; production web 8787 untouched; production DBs untouched.
- Branch only; no merge to main; no force push.

## Correctness checks performed

- Unit + CLI integration tests exercise envelope schema, data version consistency,
  expression correctness (negation sign flip, deterministic repeat), look-ahead
  truncation, PIT neutralization (including explicit zero-coverage/data-gap warning),
  correlation symmetry, workspace path guards/immutability, failed experiment retention,
  report inspect/export, quality findings and Skill documented examples.
- Real warehouse smoke run on isolated worktree artifacts (see RESULTS §4):
  doctor/catalog/factor evaluate/neutralize/correlate/lab backtest smoke/import-study/
  quality audit/report inspect all succeeded with real data and honest quality-gate
  FAIL/WARN/INCONCLUSIVE reporting.
- Baseline study artifacts were not mutated; importing/auditing wrote only under
  `artifacts/research/<id>/` and `artifacts/run_manifests/`.
- Full backend test run (round-2 review fixes): **699 collected → 697 passed, 2 skipped**
  (12 unit + 9 integration tests in the two Phase 8.4.1 test files); `ruff check .`
  clean. Frontend untouched (no Vitest/Playwright/build rerun needed).

## Issues found and fixed during self-review

1. Broadcast bug in coverage masks (`in_window[None, :]` vs `[:, None]`) → fixed and
   covered by CLI/unit tests.
2. Quantiles skipped because `n_dates` was nested under `rank_ic` → fixed and tested.
3. Synthetic fixtures without `share_capital` produced silently empty cap
   neutralization → now explicit zero-coverage warning (tested).
4. Report quality-gate status key is `overall_status` → inspect/results now fall back;
   tested on real baseline (reports FAIL correctly).
5. Experiment idempotency compared timestamps → fingerprint ignores volatile fields;
   identical retries return existing record, conflicting content rejected (tested).
6. Synthetic-as-real audit label check too narrow → now inspects question/hypothesis/
   warnings/limitations; re-tested.
7. `factor neutralize` CLI was missing `--min-names` → added and tested.

## Honest limitations / open items

- Directory isolation is a code convention, not an OS sandbox; no network/filesystem
  sandboxing for arbitrary research scripts.
- Spec `timeout_seconds` / `memory_budget_mb` are not enforced by the executor.
- Data gaps are real and disclosed, not fixed: ST SH/BJ unknown, suspension/limit
  history absent, delisted floats estimated, no calibrated market impact; baseline
  quality gate FAIL (survivorship, delisting) and reproducibility INCONCLUSIVE.
- Independent fresh-Agent acceptance A/B/C, final test-run counts and any After metrics
  are to be recorded by the coordinator; not claimed here.

## Independent acceptance integration (coordinator-run sessions A/B/C)

Three independent fresh-context acceptance sessions were run by the coordinator on
platform checkpoint `c93f117` and their sanitized deliverables are committed under
`docs/research/phase8_4_1/` (research numbers preserved exactly; not rerun here):

- **A (Claude Code, deepseek-reasoner, low volatility)** — completed `acceptance_a_low_vol`
  with 62 engine expanded-experiment entries (21 lab workspace records on disk at c93f117; fixed multi-period ingestion at HEAD); RankIC -0.0595 (HAC t -7.60) survives PIT
  neutralization (joint -0.0402/t -8.19); tradable weekly Top30 net -35.89% cum
  (-4.51% ann, Sharpe -0.307, costs 297,758 CNY, turnover 35.55x) vs theoretical EW
  +56.93% and CSI500 -1.97%; quality gate FAIL survivorship/delisting; cache IDENTICAL
  and full NUMERICALLY_EQUIVALENT; 1 failed spec-validation attempt retained;
  112 tool calls / 1,823 s / 10 failures / 4 auto-recoveries / 0 human interventions /
  0 source reads / 2 temp files / token usage UNKNOWN.
- **B (Claude Code, deepseek-reasoner, short-term reversal)** — completed
  `accept_b_reversal` with 34 engine experiment ids + 1 retained failed frequency attempt (27 lab workspace records on disk at c93f117);
  h20 Rank IC +0.0656 (HAC t 6.75); H2 tradable edge REJECTED (-87.14% cum, -19.16%
  ann, Sharpe -0.623, MDD -90.41%, costs 406,961 CNY, gross 0x -72.05%); worse than
  all 5 random seeds and 3 randomized matched controls; report regeneration byte-
  identical; cache IDENTICAL / full NUMERICALLY_EQUIVALENT; 131 tool calls /
  1,880 s / 4 failures / 4 auto-recoveries / 0 human interventions / 1 grep source
  read / 0 Python temp files (4 probe YAML + inline Python) / token usage UNKNOWN.
- **C (Codex CLI, unregistered amount-surprise factor)** — completed
  `acceptance_C_amount_surprise20` with dynamically constructed expression
  `subtract(divide(amount, rolling_mean(lag(amount, 1), 20)), 1)` (hash
  `eac5f8e244adf25a`, `factor_id=null`, zero platform source reads, no task-specific
  code); 5d Rank IC -0.0331 (t -7.93), look-ahead PASS; H1 REJECTED (-98.66% cum,
  -36.07% ann, Sharpe -1.83; low-side control -84.87%); cache IDENTICAL;
  20 tool calls / 450 s / 2 shell/jq failures / 1 auto-recovery / 0 human
  interventions / 0 temp scripts / token usage UNKNOWN.

Confirmed generic gaps from acceptance were fixed and covered by tests: reproduction
evidence ingestion by quality validate/audit, matched-random report key collision
(disambiguation + collision record; exact duplicates E_INVALID_SPEC), sub-period index
benchmark results (`by_period` + explicit unavailable reason), cost component
fields/policy (null never zero-filled), CLI discoverability/`--output`/benchmark
`operator describe`/control syntax, and Spec V2 `every_n` rebalance. Remaining
limitations (not hidden): real data gaps keep quality gate FAIL survivorship/delisting;
style/risk exposure and attribution collinearity; nav_series first-day normalization vs
headline cumulative; tradable EW benchmark FAIL flag; directory isolation is not an
OS sandbox; timeout/memory budgets not hard-enforced.

**Independent reviews A–D at `cf32e6a`:** all four returned **FIX REQUIRED** (0 P0).
A (quant correctness: 5 P1), B (agent UX: 3 P1), C (data/experiments: 2 P1), D (platform
architecture: 1 P1) confirmed reuse/genericity/no-framework and acceptance-preservation
but flagged generic defects. All P1s and actionable P2s were fixed in the follow-up
commits: presence-only reproduction is `PRESENCE_ONLY`/unverified and never PASS
(provenance-validated, latest genuine evidence decides, append-only records);
multi-period/repeated-name experiment ingestion unique ids + surfaced ingestion
errors/warnings; HAC overlap-aware lag; monotonicity fields; eligibility mask in
expression neutralization; JSON `--benchmarks` parsing; report generate `--output`
format handling; dry-run side-effect free; stable error codes preserved; read-only CLI
paths no longer call `init()`/upsert/refresh (historical metadata-only write disclosed
in `docs/PHASE8_4_1_CORRECTIONS.md`); compact `data quality`; payload-file merge; current
warehouse example config; operator benchmark hints; audit lookahead fallback; failed
record counts; Run Manifest mirror error surfacing; docs/corrections precision.
Acceptance numbers in `docs/PHASE8_4_1_RESULTS.md` are copied from preserved A/B/C
JSONs, not fabricated; acceptance sessions ran on `c93f117` and were not rerun. Four
independent reviewers A–D are to be re-run by the coordinator on the new HEAD; not
claimed complete here.


## Round-2 independent review integration

After review-fix commit `e018c64`: A round-2 **PASS** (0 P0/P1; minor P2 doc
residuals), D round-2 **PASS** (0 P0/P1; P2 order-dependent tests, provenance trust
boundary, doc counts), B round-2 **PASS** (minor P2 residuals: stale RESULTS cells,
reproduce filename, data_version on `results --experiment`/`report inspect --section`,
fields_missing empty warnings, current-example CI note), C round-2 **FIX REQUIRED**
(1 residual P1: read-only-labelled legacy commands still called `state.store()->init()`
and mutated `meta.sqlite`/`quantlab.duckdb`: universe stats/show, data query,
research list/show/status/compare/review, artifact list/show/lineage/verify, factor
compare/correlation/decay/quantile/extreme, memory read, benchmark audit, audit all).

Round-2 fixes applied: switched all documented read-only discovery/research commands to
`AppState.read_store()` (data query uses read-only DuckDB connection, no view refresh;
no init/upsert/refresh), added integration assertions for universe stats/show,
data query, research list and artifact list metadata byte/mtime invariance;
disclosed the additional production metadata-only rewrite at 2027-01-01T14:10:26Z
(not reset; data_version/parquet/paper/forward/frozen unchanged); narrowed read-only
claims to documented read-only commands (warehouse-writing commands still initialize);
`lab experiment import-study` conflicts now return `success=false`,
`E_EXPERIMENT_CONFLICT`, non-zero exit; updated stale RESULTS cells (21,415 B, engine
entries vs lab records, frozen-H1 conclusion, lookahead max diff, neutralize t -3.89),
DESIGN unchanged claim and nine modified pre-existing source files, guide reproduce
filename and data_version envelopes; `fields_missing` no longer flags empty `warnings`;
made the two formerly order-dependent integration tests self-contained via a
module-scoped study fixture; documented provenance as structural (self-asserted JSON,
not cryptographic) with filesystem trust boundary; current-warehouse example config
manually dry-run documented + schema parse test. C residual re-review and any final
reviewer confirmation remain pending coordinator; not claimed here.

## Final independent review status (coordinator-run, at `ebc1a3f`)

- **Reviewer A (Quantitative Research Correctness): PASS** at `e018c64` (round 2). 0 P0, 0 remaining P1; all 5 prior P1s FIXED (multi-period experiment ingestion/unique ids/error surfacing; overlap-aware HAC lag `max(4, ceil(horizon/spacing))` with sensitivity A h60 -7.70, B daily h20 7.09; frozen-H1 rule synthesis corrected to NOT SUPPORTED/partial; `quantiles.monotonicity` populated; presence-only reproduce never PASS). Targeted tests 20 passed; full suite 698 collected → 696 passed/2 skipped at that commit.
- **Reviewer B (Agent Usage Experience): PASS** at `e018c64` (round 2). 0 P0/P1; payload-file field preservation, runnable current-data example config + stable `E_DATA_VERSION_MISMATCH`, compact `data quality` 19,245 B (full 194,600 B) verified; documented commands exercised in isolated artifacts; remaining P2/P3 doc residuals were folded into `ebc1a3f`.
- **Reviewer D (Platform Architecture): PASS** at `e018c64` (round 2). 0 P0/P1; presence-only evidence non-PASS, report `--output` format, side-effect-free dry-run, stable error codes, ingestion errors, doctor isolation, dedupe and provenance/latest-genuine selection verified; generic unregistered expressions and no agent framework/registry duplicate confirmed; order-dependent tests fixed in `ebc1a3f`.
- **Reviewer C (Data & Experiment Management): PASS** at `ebc1a3f` (round 3). Residual P1 FIXED: all documented read-only discovery/research commands now use `AppState.read_store()`/read-only DuckDB; clone metadata hashes/mtimes unchanged for universe list/show/stats/audit, data query, research list/show/status/compare/compile/explain, artifact list/verify, memory/paper/knowledge read, backtest list/compare, factor decay/quantile, benchmark audit; historical production metadata-only rewrite at 2027-01-01T14:10:26Z disclosed in `PHASE8_4_1_CORRECTIONS.md` (not reset; data_version/parquet/paper/forward/frozen unchanged); import-study conflicts non-zero `E_EXPERIMENT_CONFLICT`; stale RESULTS cells corrected; order-dependent tests self-contained; raw acceptance/baseline files unchanged. Full suite at `ebc1a3f`: **699 collected → 697 passed, 2 skipped**, ruff clean; no main merge.

**Coordinator final state:** branch `siyu618/phase8-4-1-agent-native-research` / `phase8-4-1-agent-native-research` pushed; `origin/main` remains `376949b` (not merged, awaiting owner final review as requested). Baseline protocol/evidence commit order `c7fe52a` → `16ce59e` → `c93f117` preserved; independent fresh-session acceptance A (Claude Code), B (Claude Code), C (Codex) preserved unaltered. Remaining honest limitations: quality gate FAIL due data gaps (survivorship/delisting, ST SH/BJ, suspension/limit history, estimated delisted floats, no calibrated impact), style/risk exposures and attribution collinearity, nav_series normalization vs headline, tradable EW FAIL flag, directory-only isolation (not OS sandbox), timeout/memory budgets not hard-enforced, self-asserted provenance trust boundary, and no independent prospective OOS evidence.
