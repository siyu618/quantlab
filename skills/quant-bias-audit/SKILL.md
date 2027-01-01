---
name: quant-bias-audit
description: Use when asked to audit survivorship, look-ahead, missing-data, selection, delisting, corporate-action, universe-construction, execution, data-snooping or multiple-testing bias of the universe, a factor or a strategy in quantlab Phase 3.5.
---

# quant-bias-audit — Unified Bias Audit Engine

Deterministic Python (`src/quantlab/validation/bias_audit.py`) computes all checks; agents plan, explain and never fabricate levels.

## When to use
- Before any factor enters a formal candidate Alpha model.
- Before/after data remediation or universe changes.
- Reviewing survivorship/selection/execution concerns for a strategy.

## Core rules
- Output levels: `PASS / WARNING / FAIL / INCONCLUSIVE`; every bias type is always reported.
- Future events (delisting/suspension/returns) only ex-post diagnosis, never selection.
- `FAIL` in critical biases (survivorship, look_ahead, missing_data, universe_construction) bars a factor from formal candidate Alpha (`eligible_for_formal_alpha=false`), while still allowing exploratory runs labelled `severely_biased`.
- Default loads remediation overlay if present under `artifacts/research/phase3_5/remediation/`; use `--no-remediation` to audit pre-remediation state.

## Commands
```bash
export QUANTLAB_DATA_DIR=$HOME/quantlab/data
export QUANTLAB_ARTIFACTS_DIR=$HOME/quantlab/artifacts
uv run quantlab audit universe --json
uv run quantlab audit factor reversal_20 --json
uv run quantlab audit strategy low_liquidity --json
uv run quantlab audit all --json          # universe + 64 factors + strategies; writes artifacts/research/phase3_5/audit/bias_audit_all.json
uv run quantlab audit all --no-lookahead --json  # faster exploratory pass
```
Python API: `BiasAuditEngine(store).audit_universe() / audit_factor(id) / audit_strategy(cfg) / audit_all()`.

## Outputs
- `artifacts/research/phase3_5/factor_bias_audit.json` (from screening) and `audit/bias_audit_all.json`.
- Levels per bias type, metrics (coverage by day/year/exchange/board/delisted/ST/mcap quintile), truncation max diff, FDR q, barred reasons.
- Docs: `docs/BIAS_AUDIT_ENGINE.md`, `docs/SURVIVORSHIP_BIAS_REMEDIATION.md`.

## Phase 8.4.1 agent-native quick path

Start at `skills/quantlab/SKILL.md` (router + references). Shared quick path and constraints:
`skills/_shared/phase8_4_1_lab.md`. See `docs/AGENT_RESEARCH_GUIDE.md`.
