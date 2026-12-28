# Phase 4 Progress

Branch `phase4-ai-research-agent` (base `main` @ b7e93e8). Updated after each step; final status all DONE.

| Step | Status | Notes |
|---|---|---|
| 0. Pre-work & baseline | DONE | Read docs/skills/code; baseline tests 354 passed / 1 skipped, ruff clean; branch created |
| 1. Design docs | DONE | `docs/PHASE4_DESIGN.md`, `PHASE4_PROGRESS.md` |
| 2. P0 benchmark anomaly | DONE | A3/A4 equal_weight_all@1M lots ~98% cash root cause; theoretical gross EW +55.85% (independent +56.93%, corr 0.999996); capital sweep 10万–10亿; old artifacts preserved |
| 3. Benchmark system + audit | DONE | `agent/benchmark.py`, `agent/phase35_corrections.py`, `docs/BENCHMARK_AUDIT.md`, `docs/PHASE35_CORRECTIONS.md`, `artifacts/experiments/phase3_5_benchmark_v2/` |
| 4. Research spec/registry | DONE | 33-field strict spec, immutable versions, statuses, SQLite state (`agent/spec.py`, `store.py`) |
| 5. Workflow DAG | DONE | `agent/workflow.py` dry-run/resume/retry/timeout/cancel/parallel/cache invalidation/checkpoints |
| 6. Agent tools + CLI + skills | DONE | `agent/envelope.py`, `tools.py` (31 tools), CLI research/benchmark/memory/tools/data inspect/factor describe/shadow evaluate; 8 skills + shared core |
| 7. Research memory + import | DONE | SQLite FTS5 + Chinese substring; 14 historical records + 10 historical relations idempotent; study memories added |
| 8. Quality gate + review | DONE | 20 checks; formal_alpha_allowed only overall PASS + prospective; independent reviews recorded (001 SUPPORTED, 002 INCONCLUSIVE) |
| 9. Research 001 low-amount | DONE | `study_001_low_amount` v1 plan_hash 5993849ec9c5525c: 65 unique runs/66 attempts, 224s, 12.96GB; QG WARNING formal false; review SUPPORTED; report 26 sections |
| 10. Research 002 single vs multi | DONE | `study_002_single_vs_multifactor` v1 plan_hash 70dcb72b42b9f2e0: 27 runs/attempts, 108s, 14.9GB; QG WARNING formal false; review INCONCLUSIVE; report 26 sections |
| 11. Shadow forward validation | DONE | generate/status/evaluate/report; true prospective = 0 (latest bar 2026-12-23, target passed); 8 BACKFILLED + 8 MISSED; schedule example only |
| 12. Report (26 sections) | DONE | HTML/MD/JSON offline; byte-identical regeneration verified; headless Chrome inspected |
| 13. Tests & lint | DONE | Full suite **377 passed, 1 skipped** (baseline 354 passed + 20 new Phase 4 unit/integration tests); `ruff check .` clean |
| 14. Independent reviews & fixes | DONE | 001 & 002 independent review findings fixed and revalidated; final code+quant review in `PHASE4_REVIEW.md` |
| 15. Docs & delivery | DONE | All required docs, README/AGENTS/CLAUDE updated; branch pushed and verified `git ls-remote` |

## Risks / known issues (final)
- 2016–2025 history viewed → all results exploratory; true prospective count = 0 until a post-cutoff pre-open run.
- Data gaps: estimated float overlay (delisted), no calibrated impact/auction/limit history, ST SH/BJ unknown, industry PIT 2015+ (~99% known).
- Capacity numbers model-conditional; style-matched random deterministic nearest (seed 1 == seed 0); 001/002 conclusions nuanced (statistical residual signal vs tradable robust alpha; descriptive single-factor result vs causal/statistical claim).

## Next / final
- Final independent code+quant review and fixes; full test/lint run; push branch; verify `git ls-remote`.
