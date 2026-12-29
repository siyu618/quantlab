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
