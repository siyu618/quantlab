---
name: quant-formula-translation
description: Translate original paper equations into typed AST/QuantLab expressions with variable/unit/timing mapping, independent numpy reference validation, hand-checkable examples, truncation tests and explicit capability gaps. Use for any paper formula translation or sign/unit/lag verification.
---
> Docs: `docs/FORMULA_TRANSLATION.md`, `OPERATOR_REGISTRY.md`, `FACTOR_EXPRESSION.md`.

## Pipeline
Original Equation (evidence: page/equation) → Variable mapping (price→close/adj_close, return→daily_return, amount, volume, total/float market cap; units; available_at; raw vs adjusted) → Math representation → Typed AST (`normalize_expression`) → QuantLab operators/expression → Independent reference (`reference_eval`) → Hand-checkable example → Numerical consistency (engine vs reference on panel) → Truncation test → reusable Spec V2 or declared capability gap.

## Checklist (never silent alteration)
- Signs (negate/reversal), lags/windows (trailing trading days; calendar-month papers approximated and labelled), sort/group direction (ascending/descending; long/short side), numerator/denominator, return vs amount units (decimal vs percent; CNY turnover vs shares), raw vs adjusted price, same-day information usability, rebalance/holding/skip.
- Each core formula record: `formula_id`, `evidence_ids` (required), `equation_number`, `page_number`, `math`, `quantlab_expression` or explicit capability gap, `variables` (paper_symbol, quantlab_field, definition, units, available_at, adjustment), `hand_example`, `assumptions`, `capability_gaps`.
- Validation: hand example against independent reference; reference vs engine (`max_abs_diff`), NaN pattern; reference truncation (appending future rows must not change past); engine truncation test in Spec V2 study.
- If missing fields/factors/operators (e.g. FF-3 SMB/HML, VIX, annual calendar ILLIQ, rolling multi-lag forecast regression): declare capability/data gap; only use clearly documented proxy if marked PROXY; never call it exact replication.
- Multi-output/method identities (overlapping long-short portfolios, double sorts, IML) are computed by generic `engine/paper_methods.py` operators, not fake single expressions.

## Commands
```bash
uv run quantlab paper analyze --paper-id ID --config configs/papers/<study>.yaml [--validate-on-panel] --json
uv run quantlab paper formula --paper-id ID --json
uv run quantlab operator list|describe|search <name> --json
```
Tests: `tests/unit/test_phase5_papers.py` includes sign, unit, hand-example, independent reference, truncation, capability gap tests (synthetic only).
