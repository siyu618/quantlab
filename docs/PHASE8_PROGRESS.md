# Phase 8 Progress — QuantLab Web Workspace

Status legend: DONE / IN_PROGRESS / TODO. Updated continuously; latest entry at top.

## 2026-12-30 (build session 1)

- **DONE** Runtime-export forward counting fix (`src/quantlab/operations/runtime_export.py`):
  replaced `forward_evaluations` (counted all evaluation rows incl. legacy `INSUFFICIENT_DATA`) with split metrics:
  `forward_predictions_total`, `forward_true_prospective`, `forward_backfilled`, `forward_invalid`,
  `forward_evaluation_records`, `forward_valid_realized_returns`, `forward_pending`,
  `forward_waiting_for_data`, `forward_failed` (+ `insufficient_data`, `missed` in summary headline).
  `count_forward_outcomes` requires TRUE_PROSPECTIVE source + EVALUATED + finite plausible return + no duplicates;
  legacy INSUFFICIENT_DATA and backfilled records never count as valid. Tests added; runtime export tests pass (26 summary items).
- **DONE** Added backend dependencies `fastapi`, `uvicorn`, dev `httpx` to `pyproject.toml`/`uv.lock`.
- **DONE** `src/quantlab/web/` package: config/modes, read-only SQLite helper (immutable only when WAL absent/empty),
  TTL cache keyed by mode/window/fingerprint, Pydantic schemas, 9 routers, 11 services, isolated synthetic DEMO dataset.
- **DONE** `quantlab web [--port 8787] [--dev] [--demo] [--mode] [--replay-window]` and `quantlab web doctor`.
- **DONE** API smoke-tested in all modes (FORWARD_PAPER / HISTORICAL_REPLAY 60d+250d / DEMO): all endpoints 200;
  real forward state honest empty (PENDING_START, 0 orders/trades, 9 pending true-prospective observations, 0 valid realized returns).
- **TODO** Frontend (React+TS+Vite+Tailwind+ECharts), backend/frontend tests, Playwright visual QA rounds, performance measurement, docs/screenshots.
