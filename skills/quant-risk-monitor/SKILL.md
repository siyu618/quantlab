---
name: quant-risk-monitor
description: Phase 7 risk monitor. Use to inspect account risk snapshots/alerts, configure alert-only rules, and understand INSUFFICIENT_HISTORY/N/A handling. Behavior-changing rules require pre-frozen protocol.
---
# quant-risk-monitor

```bash
uv run quantlab daily run ...       # step 15 computes risk snapshots + alerts
uv run quantlab dashboard paper     # risk exposure + alerts panels
```
Rules: `configs/paper/risk_rules.yaml` (versioned); alerts recorded first (`risk_alerts`); no post-hoc stops. Metrics: equity, daily/cumulative/excess return vs CSI500, current/max drawdown, 20d rolling vol/Sharpe (N/A INSUFFICIENT_HISTORY when <20 observations; never annualize short samples), realized/unrealized PnL, cash ratio, gross exposure, position count, max single-name weight, industry/size/liquidity/suspended/delisting exposures, stale valuation ratio, turnover, execution ratio, transaction cost.

### Phase 7.1 additions
- `uv run quantlab health all --json` includes reconciliation anomalies, duplicate orders/trades, unsettled items, long-suspended holdings, DB size/disk/backup/metrics; dashboard overview surfaces critical alerts first.
