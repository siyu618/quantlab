# Phase 4.1 Platform Freeze Record

- **Branch**: `siyu618/phase4-1-generic-research-engine`
- **Frozen commit**: `747c5e4` (Phase 4.1: declarative generic research engine, Spec V2, operator registry, compiler/executor, lineage cache, migration 001/002, studies 003-006, fixes and tests)
- **Frozen source hash**: `a8b085c4a06cb3f79072834cb06b44f058c6421c18245951353a79aace6f6c9c`
  (computed by `uv run python scripts/phase41_source_hash.py --json`; covers `src/quantlab/**`,
  `scripts/**`, `skills/**` — 241 files; docs, `configs/research/v2/*` research specs and artifacts
  are intentionally excluded so an independent reviewer can add a new Research Spec V2 and docs
  without touching platform source)
- **Data version**: `dv_2718f96460ed` (warehouse `/Users/zhiyutian/quantlab/data` read-only)
- **Artifacts**: `/Users/zhiyutian/quantlab/artifacts` (legacy `research/phase4/` untouched; new
  generic runs under `research/phase4_1/`)
- **Freeze scope**: engine package, CLI/agent tools, scripts, skills, operator registry, compiled
  schemas/compiler/executor/lineage/report/registry, tests.

## Independent blind test protocol

1. Independent-context reviewer agent (fresh context, not involved in platform development) receives
   this frozen commit and hash, and may ONLY:
   - add a brand-new Research Spec V2 YAML under `configs/research/v2/` (new research question within
     existing available operators, not copying 001–006; must include composite factor expression,
     neutralization, a new universe filter, parameter sensitivity, control experiment, full backtest,
     quality audit, report, memory);
   - use the standard CLI (`capabilities`, `operator`, `research validate/compile/explain/register/run/
     status/report/reproduce`, `artifact verify`);
   - write a report under `docs/research/blind_test_report.md` describing only observed artifacts.
2. Reviewer must NOT modify `src/quantlab/**`, `scripts/**`, `skills/**`, existing configs, tests, or
   add execution scripts.
3. Source hash is recomputed before and after the blind test; both must equal
   `a8b085c4a06cb3f79072834cb06b44f058c6421c18245951353a79aace6f6c9c`. If a capability gap is found,
   record the failure honestly (no fake); platform extension then requires a new freeze + a new
   brand-new blind question.
4. Coordinator verifies hash after completion and records results in
   `docs/research/blind_test_report.md` / `docs/PHASE4_1_RESULTS.md`.

## Freeze #2 (after independent review fixes)

- **Commit**: `4b29528` (Phase 4.1 review fixes: report benchmark wiring & multi-period tables,
  universe/period cache keys, universe-filtered theoretical EW, benchmark generator/index fix,
  strict spec fields, memory relations, warnings/honesty fixes, tests)
- **Frozen source hash**: `18bc9e775373ca135e4b8b35a85ecddb8b53e988c207a63484b411ac0beaac60`
  (241 files; same scope `src/quantlab/**`, `scripts/**`, `skills/**`).
- Freeze #1 (`747c5e4` / `a8b085c4...`) passed the round-1 blind test with source hash unchanged,
  but independent review found P1/P2 defects; fixes were applied and the round-1 blind question is
  archived (`configs/research/v2_archive/blind_test_vol_asymmetry_round1.yaml`,
  `docs/research/blind_test_report_round1_superseded.md`). Per protocol a **brand-new blind question**
  is run against this freeze #2, with source hash verified before/after.
- Round-2 blind report target: `docs/research/blind_test_report.md`; new spec under
  `configs/research/v2/blind_test_*.yaml` (must be a new question, not 001–006 or round-1).


## Round-2 blind test outcome (against freeze #2)

- Spec: `configs/research/v2/blind_test_r2_overnight_intraday.yaml` (brand-new question: overnight-minus-intraday
  return spread composite, PIT cap/amount/vol/industry neutralisation, boards+price+liquidity universe filters,
  parameter sensitivity + component controls + matched random/benchmarks, full backtest, quality audit, report, memory).
- Independent-context reviewer agent; source hash before and after:
  `18bc9e775373ca135e4b8b35a85ecddb8b53e988c207a63484b411ac0beaac60` (equal, matches freeze #2).
- Run COMPLETED (182.3s, peak 14,620 MB, 20 experiments); plan hash `467c4118db71a194`, spec hash `f2ddd7cfca79f882`;
  report fixed benchmark fields non-null; full-period theoretical EW cross-validation PASS (1.14pp diff);
  reproduce cache_verification IDENTICAL; artifact verify 1,494/1,494 ok; quality gate WARNING 0 FAIL.
- Pre-registered hypothesis REJECTED honestly (tug_20_style RankIC HAC t +9.12 full / +7.15 aligned vs
  required <= -2; no post-hoc direction flip). Report: `docs/research/blind_test_report.md`.
