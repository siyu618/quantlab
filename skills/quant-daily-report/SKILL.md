---
name: quant-daily-report
description: Phase 7 daily report, dashboard and 14-question digest. Use to generate local Markdown/JSON/HTML artifacts (formal forward or DEMO-tagged replay) without external notifications.
---
# quant-daily-report

```bash
uv run quantlab daily report --date latest --json
uv run quantlab daily digest --date auto --json
uv run quantlab forward digest --json
uv run quantlab dashboard paper [--output PATH] --json
uv run quantlab dashboard paper --mode replay --replay-label LABEL --output PATH
```
Digest answers 14 questions: data update date, data freshness, strategies with predictions, rebalances, buys, sells, unfilled orders, winners/losers, vs CSI500, top contributor, top risk, data/trade anomalies, human action items, next-day prep complete. Dashboard is offline self-contained HTML (no CDN); empty state when no real data; DEMO banner for historical replay.

### Phase 7.1 additions
- Dashboard overview first screen answers today normal?, data up to?, trading/settlement done?, next predictions?, waiting tasks?, critical alerts?, reconciliation failures? plus Pipeline Timeline, Data Freshness, Forward Observation Timeline, Broker Execution, Account Reconciliation, Scheduler Status, Backup Status, Execution Parity; replay stays DEMO-labelled.
- Sanitized exports: `uv run quantlab runtime export|verify|summary|diff`; health: `uv run quantlab health all [--json]`.
