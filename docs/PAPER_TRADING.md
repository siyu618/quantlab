# Paper Trading (Phase 7)

Local simulation only: no broker, no live orders, no real money, no external notifications. Production forward records are read-only; accounts/orders/ledger live in `artifacts/paper/paper.sqlite` (separate from `artifacts/forward/forward.sqlite`).

## Protocol & accounts
Frozen protocol `paper_continuous_v1__6ba0c2406808` (content hash `6ba0c2406808a91cbc713ab8d89812f334f19f319952e754dd6b85c2703989fa`), frozen at 2026-12-29T11:47:44Z (19:47 CST), strictly before target open 2026-12-30 09:30 CST → `pre_open_frozen=true`. Continuous accounts may execute the real 2026-12-29 frozen signals at the 2026-12-30 open (Track C eligible). Historical simulated fills are Track B and labelled HISTORICAL_REPLAY.

| account | strategy_id | role | initial capital |
|---|---|---|---:|
| P001 | low_amount_top30 | tradable paper | 1,000,000 CNY |
| P002 | min_float_market_cap_top30 | tradable paper | 1,000,000 CNY |
| P003 | low_volatility_top30 | tradable paper | 1,000,000 CNY |
| P004 | ivol_proxy_top30 | tradable paper | 1,000,000 CNY |
| P005 | max_lottery_low_top30 | tradable paper | 1,000,000 CNY |
| P006 | reversal20_negative_control | tradable paper | 1,000,000 CNY |
| P007 | random_top30_seed20260101 | tradable paper | 1,000,000 CNY |
| B001 | theoretical_ew_market | theoretical benchmark NAV | 1,000,000 CNY (indexed) |
| B002 | csi500_index | theoretical CSI500 NAV | 1,000,000 CNY (indexed) |

Inception 2026-12-30; 9 existing TRUE_PROSPECTIVE predictions (signal 2026-12-29, target 2026-12-30) imported read-only with original hashes; classification A_REAL_FROZEN_SIGNAL, continuous_eligible=true; no forward record modified.

## Dual-track rules
- Track A == signal observation (no portfolio compounding; next-open→next-next-open, forward 1/5/10/20d, Rank IC/direction/quantile/missing ratio).
- Track B == continuous paper accounts; weekly rebalance only on frozen schedule (every 5 trading days anchored to first signal date); daily signals never silently become daily rebalances.
- Identical adjacent target weights → carry, no sell/re-buy churn.

## Commands
```bash
uv run quantlab account init --json
uv run quantlab account list|show|positions|ledger|transactions|performance|reconcile
uv run quantlab orders list|show|rejected
uv run quantlab trades list|export
uv run quantlab daily plan|run|status|resume|audit|report|history|digest
uv run quantlab attribution daily|account|position
uv run quantlab dashboard paper [--output PATH]
uv run quantlab forward digest
```
See also: `PORTFOLIO_ACCOUNT.md`, `ORDER_MANAGEMENT.md`, `PAPER_BROKER.md`, `DAILY_PIPELINE.md`, `FORWARD_PROTOCOL_V3.md`, `DAILY_OPERATIONS.md`.
