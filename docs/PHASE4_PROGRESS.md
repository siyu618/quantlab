# Phase 4 Progress

Branch `phase4-ai-research-agent` (base `main` @ b7e93e8). Updated after every step.

| Step | Status | Notes |
|---|---|---|
| 0. Pre-work & baseline | DONE | Read docs/skills/code; baseline tests 354 passed / 1 skipped, ruff clean; branch created |
| 1. Design docs | DONE | `docs/PHASE4_DESIGN.md`, `docs/PHASE4_PROGRESS.md` |
| 2. P0 benchmark anomaly | DONE | Root cause confirmed: A3/A4 equal_weight_all over ~4k names at 1M CNY with 100-share lots → ~98% idle cash; theoretical gross EW +55.85% (independent +56.93%, corr 0.999996); capital sweep 10万-10亿 done; old artifacts preserved |
| 3. Benchmark system + audit | DONE | `agent/benchmark.py`, `agent/phase35_corrections.py`, docs `BENCHMARK_AUDIT.md`, `PHASE35_CORRECTIONS.md`; artifacts `phase3_5_benchmark_v2/` |
| 4. Research spec/registry | PENDING | |
| 5. Workflow DAG | PENDING | |
| 6. Agent tools + CLI + skills | PENDING | |
| 7. Research memory + import | PENDING | |
| 8. Quality gate + review | PENDING | |
| 9. Research 001 low-amount | PENDING | |
| 10. Research 002 single vs multi | PENDING | |
| 11. Shadow forward validation | PENDING | |
| 12. Report (26 sections) | PENDING | |
| 13. Tests & lint | PENDING | |
| 14. Independent review & fixes | PENDING | |
| 15. Docs & delivery | PENDING | |

## Risks / known issues
- Real-data experiments are compute-heavy; must run through standardized CLI/workflow with checkpoints and background execution.
- 2016–2025 is already-viewed history (exploratory only).
- Shadow ledger true prospective count = 0 (latest legal bar already older than target open).

## Next
- Implement `agent/benchmark.py` + `benchmark audit` + corrected phase 3.5 benchmark experiment script/tests + `BENCHMARK_AUDIT.md` / `PHASE35_CORRECTIONS.md`.
