# Daily Trading Pipeline (Phase 7.5)

Code: `src/quantlab/paper/pipeline.py`, `signals.py`. 17 resumable steps, deterministic `run_id = day_<mode>_<YYYYMMDD>`; completed steps skipped on repeat (no duplicate fills/fees/settlement/returns/predictions); waiting steps retried when data arrives; each step records status/idempotency key/inputs/outputs/elapsed/error/reason/retry count/gate.

| # | step | notes |
|---|---|---|
| 1 | Calendar Check | Asia/Shanghai trading date in trade_calendar; weekend/holiday → NO_TRADING_DAY |
| 2 | Data Availability | stock_bars and index_bars ≥ run date; otherwise WAITING_FOR_DATA (close time ≠ local publication time) |
| 3 | Incremental Update | replay skips; forward uses data present or optional updater; records dataset freshness |
| 4 | Data Quality Audit | duplicates, non-positive prices, zero-volume, required indices, anomalies |
| 5 | Corporate Actions | cash dividends + bonus/transfer shares on ex-date; day rollover (T+1 unlock) + settlement |
| 6 | Apply Prior Frozen Orders | read frozen prediction for target date; cancel superseded open orders; apply_targets; due rebalance with no prediction → MISSED_SIGNAL |
| 7 | Simulate Executions | expire old orders; execute sells before buys; broker fills/deferrals/rejections |
| 8 | Update Positions | suspension/delisting/tradability flags; no silent drops |
| 9 | Settle Trades | T+1 cash settlement support (default 0 for A-share same-day trading cash convention) |
| 10 | Mark to Market | close marks / stale last valid price with age; delisting settlement; benchmark B001/B002 theoretical NAV; nav_history snapshot |
| 11 | Account Reconciliation | conservation/ledger/fee checks; failure blocks account settlement with diagnostics |
| 12 | Evaluate Matured Forward Predictions | only matured observations (exit day ≤ run date) via forward evaluate; replay never touches production forward ledger; Track A evaluation |
| 13 | Compute New Signals | only scheduled weekly signal dates; paper_signal_engine writes paper_predictions only; existing imported real predictions never regenerated |
| 14 | Freeze Next-Day Predictions | write-once freeze manifest; missing due strategy predictions flagged; not a rebalance day → carry |
| 15 | Risk Analysis | risk snapshots + alerts |
| 16 | Daily Report | JSON/Markdown 14-question digest |
| 17 | Archive State | content-hashed state snapshot |

Commands: `quantlab daily plan|run|status|resume|audit|report|history|digest`, `daily run --date auto [--dry-run] [--catch-up]`, `daily replay --start --end --label [--compare]`.
Modes strictly isolated: FORWARD_PAPER uses default paper DB; HISTORICAL_REPLAY refuses production DB and never touches forward ledger.
