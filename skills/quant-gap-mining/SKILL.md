---
name: quant-gap-mining
description: Phase 6.2 research gap mining. Use to discover evidence-backed research opportunities across memory, paper KB, factor/experiment/model registries, QG reports, failed experiments, replication reports and data gaps.
---
# quant-gap-mining

Commands:
```bash
uv run quantlab gap discover --json
uv run quantlab gap list [--type CONTRADICTION] [--status OPEN] [--min-priority 0.7] --json
uv run quantlab gap show --gap-id <id> --json
uv run quantlab gap search --query "reversal tail" --json
uv run quantlab gap prioritize --json
uv run quantlab gap resolve --gap-id <id> --status RESOLVED --resolution "..."
```
12 gap types: CONTRADICTION, UNEXPLAINED_RESULT, STATISTICAL_TRADING_GAP, CROSS_MARKET_DIFFERENCE, RESIDUAL_SIGNAL, REDUNDANT_FACTOR, RISK_EXPOSURE, CAPACITY_LIMITATION, DATA_QUALITY_GAP, METHODOLOGY_GAP, REGIME_DEPENDENCE, REPLICATION_GAP.

Rules: every gap carries evidence_refs; duplicates merged by signature; never pad with split duplicates; priority uses type/confidence/evidence/cost (never backtest return). Complex semantic synthesis can be written back structurally via gap JSON/API; do not fabricate evidence.

