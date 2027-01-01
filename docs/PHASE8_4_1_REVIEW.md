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
- Full backend test run: 685 collected, 683 passed, 2 skipped; `ruff check .` clean.
  Frontend untouched (no Vitest/Playwright/build rerun needed).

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
