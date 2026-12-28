# Phase 4.1 Progress Log

Branch `phase4-1-generic-research-engine` (base `main` @ `4f23f46`); data version `dv_2718f96460ed`.
All studies exploratory. Baseline: 377 passed, 1 skipped; `ruff check .` clean.

## Steps

- [x] Step 0 — baseline pytest/ruff/git inspection; architecture audit (`docs/PHASE4_1_ARCHITECTURE_AUDIT.md`), design (`docs/PHASE4_1_DESIGN.md`).
- [x] Step 1 — Research Spec V2 (`engine/spec_v2.py`) strict schema, duplicate-key loader, defaults, errors.
- [x] Step 2 — Factor expressions (`engine/expressions.py`) parser/evaluator/truncation invariant.
- [x] Step 3 — Operator registry (`engine/operators.py`) 109 operators (96 available, 13 unavailable with reasons).
- [x] Step 4 — Experiment expander (`engine/expander.py`) baseline/grid/OAT/paired/ablation/seed/sensitivity/walk-forward, dedupe/budget/statistics.
- [x] Step 5 — Artifact lineage & cache (`engine/lineage.py`) SQLite + content-addressed files + verify/recovery.
- [x] Step 6 — Compiler (`engine/compiler.py`) stages, typed DAG, stable plan hash, parameter-binding trace, capability/data resolution, unused refs.
- [x] Step 7 — Generic executor (`engine/executor.py`) + generic report (`engine/report.py`), matched random modes (`engine/matched_random.py`), registry/reproduce (`engine/registry.py`, reproduce classes/modes).
- [x] Step 8 — Phase 4 fixes: removed research_id dispatch from `agent/runner.py`; reproduce classes; matched random distinction; benchmark doc generator (`scripts/generate_benchmark_tables.py` → `docs/BENCHMARK_TABLES_GENERATED.md`, markers in BENCHMARK_AUDIT/PHASE4_RESULTS).
- [x] Step 9 — Migrate 001/002: V2 specs (`001_low_amount_v2.yaml`, `002_single_vs_multifactor_v2.yaml`); 001 A–F exact parity all metrics/parquet fields; matched-random recheck; 002 single-factor leg exact, ML leg honest capability gap; report `docs/research/001_002_migration_report.md`.
- [x] Step 10 — Parameter mutation tests (`tests/unit/test_phase4_1_engine.py`): top_n, window, capital, rebalance, cost, direction, neutralization, market, min_listing_days, seed, lag, benchmark, report style; independent accounting/fees/NAV/selection reference; 10 unit tests + 2 CLI integration tests.
- [x] Step 11 — Studies 003–006 via Spec V2 only (no per-study Python): configs + runs + `docs/research/003..006.md` + summary JSON.
- [x] Step 12 — Freeze #1 (`747c5e4` / `a8b085c4...`) + round-1 blind test (passed hash check; superseded after review fixes); review fixes commit `4b29528`; freeze #2 (`18bc9e77...`) + brand-new round-2 blind test (`blind_test_r2_overnight_intraday`, hash unchanged, hypothesis REJECTED).
- [x] Step 13 — Independent review (`docs/PHASE4_1_REVIEW.md`, verdict ACCEPT WITH FIXES; resolution addendum added), skills/AGENTS/CLAUDE/README/docs updated, full regression 390 passed/1 skipped + ruff clean, final 18-answer report in `docs/PHASE4_1_RESULTS.md`; visual benchmark docs regenerated (`BENCHMARK_TABLES_GENERATED.md`).

## Key artifacts / commits

- Generic engine artifacts: `artifacts/research/phase4_1/` (lineage.sqlite, studies, reproductions, migration, summary.json).
- Legacy Phase 4 artifacts preserved untouched under `artifacts/research/phase4/`.
- Benchmark tables generated from artifacts: `docs/BENCHMARK_TABLES_GENERATED.md`.
- Migration comparison: `artifacts/research/phase4_1/migration/001_002_comparison.json`.
