---
name: quant-research-report
description: Use when asked to generate, regenerate, inspect or deliver a study report (offline self-contained HTML/Markdown/JSON, 26 sections) including charts, heatmaps, tables, conclusion, limitations, reproduce commands.
---
Read `skills/_shared/research-agent-core.md` first.

## When to use
- "生成/重生成研究报告 / HTML / Markdown / JSON"
- "交付研究结果与复现命令"

## Steps / CLI
```bash
uv run quantlab research report --study-id <study_id> --json
uv run quantlab research report --study-id <study_id> --output /path/report.html --json
```
Artifacts default: `artifacts/research/phase4/<study_id>/report/{report.html,report.md,report.json}`
plus source payload `artifacts/research/phase4/<study_id>/report_payload.json`.
Report sections 1–26: Executive Summary, Research Question, Hypotheses, Data Quality,
Universe, Experiment Design, Benchmark Validity, Factor Analysis, NAV, Excess Return, Max
Drawdown, Yearly Return Heatmap, Rolling Sharpe, Style Exposure, Industry Exposure,
Trading Cost, Capacity, Attribution, Robustness, Statistical Significance, Failed
Experiments, Independent Review, Conclusion, Known Limitations, Next Directions, Reproduce
Commands.

## Constraints
- Self-contained/offline: no external CDN/fonts/scripts; deterministic regeneration is
  byte-identical from saved payload (no wall-clock timestamps inside report).
- Report must state research stage EXPLORATORY, data version, plan hash, quality gate and
  independent review status; failed experiments are never hidden.
- Inspect HTML in an actual browser when doing final delivery (open file:// in Chrome).

## Failure handling
- Missing payload → rerun study `research run --study-id ...` or `research report` fallback
  rebuilds from study artifacts; `E_SPEC_NOT_FOUND` if study not registered.
- `--output` copies HTML byte-identically.

## Output format
Artifact paths (HTML/MD/JSON), n_sections=26, summary of quality gate/review/conclusion.

> **Phase 4.1**: reports are generated from generic artifacts/plan (`quantlab research report --id <id> --json`), deterministic and offline; report style/config changes do not rerun backtests; benchmark tables generated from artifacts by `scripts/generate_benchmark_tables.py`.

## Phase 8.4.1 agent-native quick path

Start at `skills/quantlab/SKILL.md` (router + references). Shared quick path and constraints:
`skills/_shared/phase8_4_1_lab.md`. See `docs/AGENT_RESEARCH_GUIDE.md`.
