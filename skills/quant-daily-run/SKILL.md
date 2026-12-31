---
name: quant-daily-run
description: Phase 7 daily paper-trading pipeline. Use to run/plan/resume/audit the 17-step daily workflow after data update, check waiting data gates, replay isolated historical days, and generate daily report/digest. Never installs timers.
---
# quant-daily-run

Commands (global `--data-dir/--artifacts-dir` before subcommand):
```bash
uv run quantlab daily plan --date auto --json
uv run quantlab daily run --date auto [--dry-run] [--catch-up] --json
uv run quantlab daily status [--run-id ID] --json
uv run quantlab daily resume --run-id ID --json
uv run quantlab daily audit [--run-id ID] --json
uv run quantlab daily report --date latest --json
uv run quantlab daily digest --date auto --json
uv run quantlab daily history --json
uv run quantlab daily replay --start YYYY-MM-DD --end YYYY-MM-DD --label LABEL [--compare]
```
Steps: Calendar → Data Availability → Incremental Update → Data Quality → Corporate Actions → Apply Frozen Orders → Executions → Positions → Settle → Mark to Market → Reconciliation → Evaluate Matured Forward → Compute Signals → Freeze Next-Day → Risk → Report → Archive.
Rules: Asia/Shanghai dates; wait on missing data (no fake predictions/fills); repeat same day skips completed steps (no duplicate orders/trades/fees/nav); weekly strategies rebalance only on frozen schedule; mode `replay` requires isolated DB and never touches production forward ledger; `FORWARD_PAPER` uses production paper DB.

### Phase 7.1 additions
- One-command chain: `uv run quantlab daily run --date auto [--dry-run] [--no-update]` (gate → missed-day/unfinished resume → stock/index/reference update → readiness → fills/settlement/reconcile → forward/Track A → new signals → risk → report → dashboard → audit).
- `daily doctor`, `daily resume`, `scheduler gate|simulate`; four-run WAITING_FOR_DATA recovery; no duplicate ops on repeat/failure/crash; structured trace via `logs`/`trace`.
- Data readiness: `quantlab data readiness --date auto --write`; never judge readiness by MAX date alone.

> **Phase 8:** read-only web workspace (`uv run quantlab web`, `quantlab web doctor`) exposes paper/forward/research/data/operations via FastAPI + React; see `skills/quant-web-workspace/SKILL.md` and `docs/WEB_WORKSPACE.md`.


## Phase 8.3.2
- Runtime/deployment checks: `uv run quantlab ops version|doctor|status|verify|deploy [--dry-run|--apply]|rollback`; local deploy never git pull/reset, refuses active jobs/dirty tree, rolls back to preserved release; see `docs/RUNTIME_OPERATIONS.md`.
- Two forward tracks are always reported separately: legacy `forward.sqlite` (weekly account cadence) vs V3 daily observations (daily cadence); never merge counts.
- Benchmark authority: derived benchmark v2 restated fields; original placeholder rows immutable; 2026-12-31 reconciliation ERROR is truthful (stored legacy placeholders).
- Scheduler remains NOT_INSTALLED unless owner-authorized `--apply` + `QUANTLAB_ALLOW_TIMER_INSTALL=1`.
