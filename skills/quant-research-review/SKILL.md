---
name: quant-research-review
description: Use when asked to independently review a study, verify conclusions, find counterexamples, check benchmark/data/leakage issues, or record a review verdict (SUPPORTED/REJECTED/INCONCLUSIVE). Must run in independent context when possible.
---
Read `skills/_shared/research-agent-core.md` first.

## Roles & protocol
Roles (may be separate agents/contexts, not always 5): Research Planner, Data Auditor,
Quant Researcher, Risk Analyst, **Independent Reviewer** (independent context preferred).
Reviewer checks: hypothesis/null, data version & PIT, params & search space, code/engine
implementation, train/valid/test splits & purge/embargo, conclusion vs evidence,
statistics/multiple testing, failed experiments retained, cash/positions/lots/costs,
benchmark validity, active search of disconfirming evidence/counterexamples. High return /
Sharpe / low MDD anomalies trigger extra data & implementation review.

## Steps / CLI
```bash
uv run quantlab research show --id <study_id> --json
uv run quantlab research status --id <study_id> --json
uv run quantlab benchmark audit --scope phase35 --json
uv run quantlab research review --id <study_id> --json         # inspect current state
# record only real independent review (never fabricate):
uv run quantlab research review --id <study_id> --reviewer "<agent/context>" \
  --independent-context --verdict INCONCLUSIVE --conclusion "<...>" --json
```
Verdicts: SUPPORTED / REJECTED / INCONCLUSIVE — decided by evidence, not profitability.
If no independent agent is available: leave `pending-review` in `independent_review.json`,
do not create a review record; tell the user review is pending.

## Checklist
See `src/quantlab/agent/review.py` CHECKLIST (13 items). Include disconfirming evidence
searched and anomalies reviewed in the review payload.

## Failure handling
- Invalid verdict → `E_INVALID_SPEC`; reviewer identity required.
- Review contradicts report conclusion → flag, rerun/report regeneration; never edit
  historical failed results.

## Output format
Review record JSON (status, verdict, independent_context, checklist, findings,
disconfirming_evidence, conclusion) + concise summary of severe issues.

> **Phase 4.1**: review reproducibility via `quantlab research reproduce --id <id> --mode cache_verification|report|full --json` (IDENTICAL/NUMERICALLY_EQUIVALENT/DIFFERENT/MISSING_ARTIFACT/INVALID/FAILED); verify `quantlab artifact verify --json`; never fabricate review records; blind tests require source hash unchanged.

## Phase 8.4.1 agent-native quick path (also available)

For a fresh agent or a new factor/strategy question, start at `skills/quantlab/SKILL.md`
(router) and its `references/`. Reuse these generic commands before writing specs/scripts:
`quantlab doctor --json`; `quantlab data catalog|describe|quality --json`;
`quantlab factor evaluate|neutralize|correlate --json` (arbitrary safe expressions);
`quantlab lab backtest run|status|results|compare --json`;
`quantlab lab experiment create|fail|list|show|compare|reproduce|import-study --json`;
`quantlab lab report generate|inspect|export --json`;
`quantlab lab quality validate|audit|bias-check --json`;
`quantlab lab workspace init|show --json`. See `docs/AGENT_RESEARCH_GUIDE.md` and
`docs/AGENT_TOOL_CATALOG.md`. Existing Phase 3–8 commands/artifacts remain unchanged.
