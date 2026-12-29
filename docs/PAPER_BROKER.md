# Paper Broker (Phase 7.4)

Code: `src/quantlab/paper/broker.py`, `data.py`. Fully local simulator; no broker/live orders.

## Models
| model | price | quantity |
|---|---|---|
| THEORETICAL_OPEN | real target-day open + configured slippage (5bp) | requested qty (board-lot aligned) |
| CONSERVATIVE_OPEN | same | capped at `conservative_open_fraction` (default 5%) × prior trading-day volume |
| ADV_CONSTRAINED | same | capped at `participation_rate` (10%) × prior 20-day ADV volume |
| STRESS_EXECUTION | 3× slippage + 0.2% adverse impact | 0.5 × ADV_CONSTRAINED cap |

## Reused rules
`execution/costs.py` (commission 3bp min 5 CNY; historical sell stamp duty; historical transfer fee; slippage embedded in exec price; costs rounded to cents) and `execution/rules.py` (main/ChiNext 100-lot; STAR min 200+1; BSE 100+1; limit-up blocks buy, limit-down blocks sell using theoretical limit from prior close adjusted for ex-rights; ST ±5% main board when known; IPO <10-day exemption). T+1 enforced by available quantity. Suspension/missing bar → DEFERRED (position kept/cash released only on terminal status); delisted → REJECTED or delisting settlement at last close with haircut. Insufficient cash reduces qty to max affordable board-lot size or rejects.

## Honest disclosure
- Real public data: target-day open price and historical volume/ADV from warehouse.
- Simulation assumptions: slippage, impact, participation caps, conservative open fraction, order sequence.
- Unavailable: opening-auction volume, order-book depth, queue position, calibrated market impact, exact partial fills.
- Never uses target-day high/low/close or target-day full-day volume for opening fill decisions; capacity uses only data strictly before the execution date.
