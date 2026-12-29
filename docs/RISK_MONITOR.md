# Risk Monitor (Phase 7.6)

Code: `src/quantlab/paper/risk.py`; rules `configs/paper/risk_rules.yaml` (versioned `1.0.0`) with safe defaults.
Per account daily snapshot (`risk_snapshots`), alerts (`risk_alerts`, unique per account/date/rule):
total_equity, daily/cumulative/excess return vs CSI500, current/max drawdown, 20d rolling annualized vol & Sharpe (N/A `INSUFFICIENT_HISTORY` when <20 daily observations; never annualized from short samples), realized/unrealized PnL, cash ratio, gross exposure, position count, max single-name weight, industry/size/liquidity/suspended/delisting exposures, stale valuation ratio/count, turnover, execution ratio (filled/requested today), transaction cost ratio, trades/orders today.
Rules are **alerts only**; any behavior-changing rule (e.g. risk freeze/liquidation) must be pre-registered in a frozen protocol version before account start — no post-hoc stops after seeing returns. Defaults flag single weight >25%, drawdown <−15%, stale valuation ratio >10%, daily loss <−5%, suspended exposure >20%, delisting exposure >0, gross exposure >1 (critical), cost ratio >0.5%, execution ratio <80%.
CLI: `quantlab daily run` step 15; `quantlab account show`/risk snapshot via DB; scheduler/dashboard display alerts.
