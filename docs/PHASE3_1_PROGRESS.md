# Phase 3.1 Progress — Selection Strategy Benchmark & Negative Alpha Research

Branch: `siyu618/phase3-1-selection-benchmark` (base `main` @ `ca76749`).
Real warehouse: `/Users/zhiyutian/quantlab/data` (`dv_aa0f5ec7e4e8`).
Artifacts: `/Users/zhiyutian/quantlab/artifacts`.
Research stage: **exploratory** (2016–2025 including 2023–2025 was already viewed in Phase 2).

## Status log

_Updated at each milestone; survives context compaction / session restart._

### 2026-12-25 — M0: orientation & baseline
- Done: read README/AGENTS/CLAUDE/Phase 2/3 docs & review, engine/runner/strategies/
  config/experiment/report/CLI code; ran baseline `uv run pytest -o addopts="" -q`
  → **224 passed, 1 skipped**; benchmarked engine (load 2.6s, single run 7.1s
  valid_observations / 9.1s trading_days; simulation 0.7–0.9s).
- In progress: Phase 3.1 engineering (selection modes, risk filters, batch runner,
  experiment CLI, phase3_1 experiment orchestrator/report).
- Blockers: none.
- Next: implement selection/filter extensions + tests → BatchRunner → run real
  experiments group by group → gap analysis → report → independent review → docs.

## Milestones
- [ ] M1 Selection/filters/engine extensions + unit tests
- [ ] M2 BatchExperimentRunner + Monte Carlo framework + tests
- [ ] M3 Group 1 strategy comparison (A–M) + window sensitivity
- [ ] M4 Group 2 Monte Carlo (10 / 100 / 1000)
- [ ] M5 Group 3 rank-return relationship (research + engine)
- [ ] M6 Group 4 risk filters
- [ ] M7 Group 5/6 sensitivity & capital
- [ ] M8 Group 7 cost attribution + Group 8 yearly/regimes
- [ ] M9 Execution-gap reconciliation
- [ ] M10 Chinese HTML report + inspection
- [ ] M11 Independent review + fixes + reruns
- [ ] M12 Final docs, 15 answers, commit & push
