---
name: quant-forward-observation
description: Phase 6.0 real forward observation. Use to initialize/register frozen observation strategies, generate write-once predictions from latest closed data with real timestamps, evaluate append-only, report and audit. TRUE_PROSPECTIVE requires generated_at before target open and data cutoff == signal date; stale data is INSUFFICIENT_DATA.
---
# quant-forward-observation

Commands:
```bash
uv run quantlab forward init --json
uv run quantlab forward register --json
uv run quantlab forward status --json
uv run quantlab forward generate [--strategies id1,id2] --json
uv run quantlab forward evaluate --json
uv run quantlab forward report --json
uv run quantlab forward audit --json
```
9 frozen observation strategies (all observation-only): theoretical EW, CSI500 index, low amount, min float market cap (remediated overlay), low volatility, IVOL proxy, low-MAX, 20d reversal negative control, random Top30 seed 20260101.

Hard rules: `TRUE_PROSPECTIVE` only when `data_available_at <= generated_at < target_execution_time` and `data_cutoff == signal_date < target` next trading day. Predictions write-once by (strategy, version, target); conflicting content raises; evaluations append realized open-to-next-open execution/return separately. Never simulate timestamps, never label historical replay prospective, never overwrite prediction provenance. If data stale: try incremental update preserving versions; record blocker; mark INSUFFICIENT_DATA. Optional launchd/cron examples are documentation only — never install timers without owner approval. No broker/orders.

