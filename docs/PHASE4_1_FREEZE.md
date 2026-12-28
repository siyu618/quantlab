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
