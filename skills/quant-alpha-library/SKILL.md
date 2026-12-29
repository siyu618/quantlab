---
name: quant-alpha-library
description: Phase 6.8 Alpha Library. Use to register alphas with metadata/lifecycle, inspect separated evidence dimensions (predictive/independence/tradability/stability/data quality/forward), leaderboards, families/lineage/rejected records; never auto-promote to FORWARD_VALIDATED or live trading.
---
# quant-alpha-library

Commands:
```bash
uv run quantlab alpha register --research-id <id> --json
uv run quantlab alpha register --payload-file alpha.json --id <alpha_id> --json
uv run quantlab alpha list|show --id <id>|candidates|rejected|family|lineage --id <id> --json
uv run quantlab alpha leaderboard --dimension predictive|independence|tradability|stability|data_quality|forward_evidence --json
uv run quantlab alpha compare --alphas id1,id2 --json
```
Lifecycle: DRAFT → REGISTERED → SCREENED → RESEARCHED → REJECTED/INCONCLUSIVE → SHADOW_CANDIDATE → SHADOW_RUNNING → FORWARD_VALIDATED → DEPRECATED → ARCHIVED. Historical exploration never auto-promotes; FORWARD_VALIDATED requires real forward evidence with true_prospective_count > 0 and evidence refs. Leaderboard reports dimensions separately — never rank by return/Sharpe alone. Rejected/inconclusive records are preserved. No broker/live trading ever.

