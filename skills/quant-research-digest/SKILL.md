---
name: quant-research-digest
description: Phase 6 research digest and 20-section offline dashboard. Use to generate Markdown/HTML/JSON digest answering the 10 digest questions (never only best strategy) and the offline dashboard.
---
# quant-research-digest

Commands:
```bash
uv run quantlab research digest [--output DIR] --json
uv run quantlab dashboard generate [--output DIR] --json
```
Digest answers 10 questions: what researched today; new problems/gaps; hypotheses proposed; experiments completed; hypotheses rejected; hypotheses worth observing; duplicate factors; risks needing human judgment; time/compute consumed (real elapsed/memory/cache hit rate; token budget unknown if not exposed); next most valuable research. Never showcase only the best strategy; report failures/negative results and unavailable evidence.

Dashboard sections (20): overview, gaps, new hypotheses, autonomous questions, hypothesis lifecycle, queue, budgets, new factors, factor correlation heatmap, factor clusters, IC decay curves, multifactor comparison, returns/drawdown, costs/turnover, tail risk, failed hypotheses, overturned historical conclusions, independent reviews, forward observation status, next-round suggestions. Read-only from real artifacts/ledgers; do not fabricate metrics.

