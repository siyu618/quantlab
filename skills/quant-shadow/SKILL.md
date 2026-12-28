---
name: quant-shadow
description: Use when asked to initialize, generate, validate, compare, report or inspect the quantlab Phase 3.5 shadow forward validation ledger (local simulation only, write-once, true prospective rules).
---

# quant-shadow — Shadow Forward Validation

Code: `src/quantlab/experiments/phase35_shadow.py`; CLI `quantlab shadow ...`; ledger `artifacts/research/phase3_5/shadow/`.

## Rules
- Local simulation only: no broker connection, no orders, no installed timers (templates only under `configs/shadow/`).
- Predictions write-once by content hash; identical content idempotent; differing content raises and never overwrites.
- Provenance: `true_prospective` requires `generated_at < target execution open (09:30 CST = 01:30 UTC)` AND all inputs available on/before signal date. Otherwise `backfilled_post_target` or `historical_replay`; never counted as prospective.
- Never fake timestamps. As of 2026-12-28 latest warehouse bar is 2026-12-23, target 2026-12-24 passed → true prospective = 0, pending.
- Candidates (8): low_amount_30, float_cap_30/50 (bias diagnostic, observation-only), family_equal_multi_factor_30, ridge_multi_factor_30, risk_constrained_multi_factor_30, cost_optimized_multi_factor_30, random_benchmark_30. Formal candidates must pass bias audit; failing ones observation-only.
- Each prediction stores generated_at, input_cutoff, universe snapshot/hash, factor values, model/data/code versions, weights, observation_only, bias_audit_gate.

## Commands
```bash
uv run quantlab shadow init --json
uv run quantlab shadow generate --json          # latest closed legal data; writes ledger
uv run quantlab shadow validate --json
uv run quantlab shadow status --json
uv run quantlab shadow compare --json
uv run quantlab shadow report --json
```
Artifacts: `predictions/<candidate>/<signal_date>.json`, `universe_snapshots/`, `validations/`, `models/`, `latest_generation.json`, `report.md`, `validation_summary.json`.
Docs: `docs/FORWARD_VALIDATION.md`, `docs/PHASE3_5_RESULTS.md`.
