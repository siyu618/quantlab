# Agent Context Builder (Phase 8.3)

Code: `src/quantlab/assistant/context.py`; API `POST /api/v1/assistant/context`.

## Principles

* The frontend sends **only** `context_type`, `entity_id` (optional) and small filters
  (`date/start/end/range/account_id/strategy_id/status/symbol/tab/q`). It never sends
  numbers, summaries or DOM content.
* The backend re-fetches the context from trusted read-only services under the active
  data mode (`FORWARD_PAPER` / `HISTORICAL_REPLAY` / `DEMO`) and caches by mode
  fingerprint. Any frontend-supplied summary/numbers are ignored.
* Entity ids are validated (`^[^/\\..\x00]{1,80}$` style guard); traversal is rejected 400.
* Context carries `data_mode`, `as_of`, `data_version`, `data_updated_at`, warnings and
  `synthetic_demo` so the agent and UI can state provenance.
* Strict mode isolation: context built under one mode is never reused in another mode.
  Session context is rebuilt in the session's mode; mismatches add a warning and the old
  context is replaced by a trusted rebuild. Frontend sends a fresh session automatically
  when page mode changes (`modeMismatch` banner).

## Context types

| Type | Entity | Source | Level-1 summary |
|---|---|---|---|
| `Overview` | — | `services.overview` | KPIs, account count, findings count, issue/alert counts |
| `Account` | account id | `services.paper.get_account` + positions total | equity, cash, market value, daily PnL, cumulative return, positions |
| `Position` | account id | as Account | positions-focused summary |
| `Order` | order id | `services.paper.get_order` | order status/side/symbol/quantities/fill/reject (generic list context if no id) |
| `Trade` | trade query | `services.paper.list_trades` | match count + bounded sample |
| `Forward` | — | `services.forward.summary` + daily observation status | split forward metrics + daily factor observation status |
| `Factor` | factor id | `services.factors.get_factor` | name/category/direction/formula/lifecycle/availability/metrics |
| `Research` | study id | `services.research.get_study` | title/status/origin/verdict |
| `Experiment` | run id | `services.experiments.get_experiment` | strategy/status/metrics |
| `Paper` | paper id | `services.papers.get_paper` | title/authors/year/market/replication status/topics |
| `Dataset` | dataset name | `services.data_center` | rows/date range/status |
| `Pipeline` | — | `services.operations.overview` | health, latest run, scheduler installed |
| `Error` | — | sanitized UI message | re-checked via tools (frontend text is untrusted) |

Each context object includes: `context_type`, `entity_id`, `display_name`, `route`,
`data_mode`, `replay_window`, `as_of`, `data_version`, `filter_snapshot`, `summary`,
`reference_ids`, `allowed_tools`, `warnings`, `level4_artifacts`, `synthetic_demo`.

## Layers & budget

* **Level 1** — compact summary returned to UI and injected into the prompt
  (`context_brief`, ≤2,200 chars, sanitized JSON).
* **Level 2** — requested aggregates obtained by tools on demand.
* **Level 3** — detailed rows via local tools.
* **Level 4** — artifact/report references as IDs and safe routes only (no raw paths).

Context summaries are bounded; tool results sent back to the model are truncated to
6,000 chars; event payloads and audit rows are sanitized/bounded. Staleness is visible via
`as_of` vs `data_updated_at`/latest complete trading day; when a page changes, the UI
shows a “page changed — update context?” banner with Update/Keep actions. `allowed_tools`
per type is exposed as a UI/prompt hint; the registry still enforces validation and
permission on every call.

## Citations

Every tool result includes `data_mode`, `data_version`, `as_of`, `tool_call_id` and
`citations` (`type`, `id`, `source`, `route`/`date`). The system prompt requires final
answers to cite tool_call_id/data_version/ids; the UI renders routes as safe internal links.
