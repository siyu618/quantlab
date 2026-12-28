# Phase 4.1 Progress Log

Branch `phase4-1-generic-research-engine` (base `main` @ `4f23f46`); data version `dv_2718f96460ed`.
All studies exploratory. Baseline: 377 passed, 1 skipped; `ruff check .` clean.

## Steps

- [x] Step 0 — baseline pytest/ruff/git inspection; architecture audit (`docs/PHASE4_1_ARCHITECTURE_AUDIT.md`), design (`docs/PHASE4_1_DESIGN.md`).
- [ ] Step 1 — Research Spec V2 (`engine/spec_v2.py`) + strict schema and defaults.
- [ ] Step 2 — Factor expressions (`engine/expressions.py`).
- [ ] Step 3 — Operator registry (`engine/operators.py`) with availability.
- [ ] Step 4 — Experiment expander (`engine/expander.py`).
- [ ] Step 5 — Artifact lineage & cache (`engine/lineage.py`).
- [ ] Step 6 — Compiler (`engine/compiler.py`) + plan/explain/parameter binding.
- [ ] Step 7 — Generic executor (`engine/executor.py`) + report.
- [ ] Step 8 — Phase 4 fixes: remove research_id dispatch, reproduce classes, matched random modes, benchmark doc generator.
- [ ] Step 9 — Migrate 001/002 V2 specs + old vs new comparison.
- [ ] Step 10 — Parameter mutation tests.
- [ ] Step 11 — Studies 003–006 via generic engine (specs only).
- [ ] Step 12 — Freeze source hash + independent blind test.
- [ ] Step 13 — Skills/AGENTS/CLAUDE/README/docs, full tests, final report.
