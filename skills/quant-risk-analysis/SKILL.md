---
name: quant-risk-analysis
description: Use when asked about risk, volatility, drawdown, exposures (style/industry/size/liquidity), attribution, concentration, regime dependence, liquidity/capacity stress or target vs actual gaps. Wraps risk analysis, attribution and study artifacts.
---
Read `skills/_shared/research-agent-core.md` first.

## When to use
- "回撤/波动/暴露/归因/集中度/regime 分析"
- "收益是不是只来自小市值或少数年份？"
- "容量和流动性风险如何？"

## Steps / CLI
```bash
uv run quantlab risk exposure --json          # existing Phase 3.5 risk commands (if caches present)
uv run quantlab risk attribution --json
uv run quantlab research show --id <study_id> --json
uv run quantlab research status --id <study_id> --json
```
Read study artifacts:
- `artifacts/research/phase4/<study_id>/risk_analysis.json` (rolling 12m/36m, weekly
  active HAC vs EW, exposures percentiles vs universe, return correlations, cash/fill).
- `attribution.json` (style/industry/specific approximate attribution; specific residual is
  NOT alpha; delisting settlement P&L).
- `robustness.json` (capital 10万-1亿, cost 0x-3x, liquidity caps; all model-conditional).

## Constraints
- Capacity and impact are model-conditional stress tests, not real capacity; missing
  calibrated impact/opening-auction volume/historical limit prices must be disclosed.
- Industry PIT snapshots exist from 2015-01-30 (49 quarterly snapshots; ~99% known coverage among eligible, unknown ~0.1%; categories change PIT); ST legacy SZ only.
- Never present specific residual or high return/low vol anomaly as alpha without audit.

## Failure handling
- Missing risk cache → fall back to study artifacts or report INCONCLUSIVE; do not fabricate
  exposures. High-return anomaly → escalate to `quant-research-review` extra data/implementation audit.

## Output format
Exposure percentiles, industry weights, drawdown/rolling stats, attribution contributions
with method note, capacity/cost stress table, limitations.

> **Phase 4.1**: attribution/exposure via spec `attribution` block (`style_controls`, `industry`, `rolling_months`); generated report includes style/industry exposure, capacity diagnostic (model-conditional), attribution approximation (specific residual ≠ alpha).
