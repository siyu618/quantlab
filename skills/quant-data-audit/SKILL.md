---
name: quant-data-audit
description: Use when asked about data quality, coverage, gaps, PIT availability, survivorship bias, benchmark validity or whether A2/B2 data can be trusted for a study. Wraps data inspect/coverage/audit, benchmark audit, bias audit and memory limitations.
---
Read `skills/_shared/research-agent-core.md` first.

## When to use
- "数据覆盖/缺口是什么？哪些数据问题影响结论可信度？"
- "这个策略有幸存者偏差吗 / 756% 最小流通市值可信吗？"
- Before registering any research spec.

## Steps / CLI
```bash
uv run quantlab data inspect --json
uv run quantlab data coverage --report --json
uv run quantlab data audit --json
uv run quantlab data status --json
uv run quantlab benchmark audit --scope phase35 --json     # theoretical EW cross-validation + legacy A3/A4 audit
uv run quantlab benchmark audit --run-id <run_id> --json
uv run quantlab memory search --query "幸存者偏差 流通股本 数据缺口" --json
```
Read primary docs: `docs/DATA_COVERAGE.md`, `docs/BENCHMARK_AUDIT.md`,
`docs/PHASE35_CORRECTIONS.md`, `docs/SURVIVORSHIP_BIAS_REMEDIATION.md`,
`docs/FLOAT_SHARES_DATA_AUDIT.md`, `docs/MARKET_CAP_DATA.md`.

## Checks & constraints
- Never claim data is official when estimated: `rem_phase35_v1` float shares are Tencent
  turnover-implied, all `estimated`, overlay only.
- Known gaps: free-float shares, historical limit prices, opening-auction volume,
  delisting announcement dates, calibrated impact, BJ/ST (legacy only SZ), industry PIT
  snapshots exist from 2015-01-30 (~99% known coverage; unknown ~0.1%); true prospective count 0.
- Theoretical EW benchmark must pass independent cross-validation; CSI indices are price
  indices (exclude dividends); A3/A4 legacy equal_weight_all@1M are cash-constrained and
  FAIL benchmark audit.
- Unavailable data = INCONCLUSIVE in quality gate, never PASS.

## Output format
Summaries + artifact paths + list of unresolved gaps; cite artifact JSON paths and data
version. Error handling: `E_DATA_UNAVAILABLE` means sync/coverage missing; report exact
error, never invent coverage.

> **Phase 4.1**: use `quantlab capabilities --json` and `quantlab data inspect --json`; data gaps (ST SH/BJ unknown, estimated float shares for delisted, PIT industry coverage, no limit prices/auction/impact) must be recorded in the Research Spec/report; unsupported data capability fails `UNSUPPORTED_CAPABILITY`.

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
