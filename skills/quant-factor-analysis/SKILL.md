---
name: quant-factor-analysis
description: Use when asked to analyze a factor's IC/RankIC, ICIR, HAC t-stat, quantile returns, monotonicity, decay, factor correlations, neutralization or residual predictive power. Wraps factor list/describe/analyze/compare plus study factor-analysis artifacts.
---
Read `skills/_shared/research-agent-core.md` first.

## When to use
- "分析低成交额/反转/动量的 IC、分组收益、单调性"
- "中性化后还有没有预测力？"
- "两个因子相关吗 / 哪些因子是同公式多窗口？"

## Steps / CLI
```bash
uv run quantlab factor list --json
uv run quantlab factor describe --factor amount_mean_20 --json
uv run quantlab factor analyze --factor reversal_20 --start 2016-01-01 --end 2025-12-31 --json
uv run quantlab factor compare reversal_10 reversal_20 --json
uv run quantlab factor quantile --factor amount_mean_20 --groups 10 --horizon 5 --json
```
For a registered study, factor analysis runs inside the workflow and is saved to
`artifacts/research/phase4/<study_id>/factor_analysis.json` (RankIC/ICIR/HAC t, quantiles,
double sort, correlations, direction drift). Prefer reusing study artifacts.

## Constraints
- IC/RankIC are statistical, not tradable returns; report HAC t (overlap-aware) and sample
  size; do not treat same-formula windows as independent factors.
- Neutralization must use then-known cross-sectional data only (per-date rank-OLS); report
  common universe vs original universe coverage separately.
- No future data in factors; forward returns next-open execution-aware.

## Common errors / failure handling
- Missing factor → `factor describe`/`list`; unavailable `free_float_market_cap`.
- Weekly cache may only contain `weekly_fwd_h5.npy`; do not fabricate other horizons.
- If computation too heavy, run research workflow in background with checkpoints.

## Output format
Tables of RankIC/ICIR/HAC t/p, quantile group means/monotonicity, coverage; label
EXPLORATORY; artifact paths.

> **Phase 4.1**: factor expressions are declarative in Research Spec V2 (`features`: `rolling_std`, `rolling_corr`, `pct_change`, `neutralize`, ...) — no new Python per factor; inspect `quantlab operator describe <op> --json`; use `analytics.ic.<feature>.ic.rank_ic.hac_t` acceptance metrics; truncation test enforced.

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
