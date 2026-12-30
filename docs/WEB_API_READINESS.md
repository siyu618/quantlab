# Web API Readiness — Phase 8 Stable Read-Only Query Interfaces

Module: `src/quantlab/operations/webapi.py`. No HTTP service is started and no external
dependency is used. A future read-only API/UI can expose these domain objects and query
contracts directly.

## Domain objects (14)

| domain | schema | source |
|---|---|---|
| SystemHealth | `quantlab.api.system_health.v1` | health snapshot (read-only) |
| DailyRunSummary | `quantlab.api.daily_run_summary.v1` | `paper.sqlite` daily_runs + run_steps |
| AccountSummary | `quantlab.api.account_summary.v1` | `paper.sqlite` accounts |
| PositionSummary | `quantlab.api.position_summary.v1` | `paper.sqlite` positions (internal only; never in sanitized exports) |
| PerformanceSeries | `quantlab.api.performance_series.v1` | `paper.sqlite` nav_history |
| RiskSummary | `quantlab.api.risk_summary.v1` | `paper.sqlite` risk_snapshots + risk_alerts |
| ForwardObservation | `quantlab.api.forward_observation.v1` | `forward.sqlite` observations + evaluations |
| OrderSummary | `quantlab.api.order_summary.v1` | `paper.sqlite` orders |
| TradeSummary | `quantlab.api.trade_summary.v1` | `paper.sqlite` trades |
| AlphaSummary | `quantlab.api.alpha_summary.v1` | research alpha library artifacts (EXPLORATORY) |
| ResearchSummary | `quantlab.api.research_summary.v1` | research report artifacts (EXPLORATORY) |
| PaperSummary | `quantlab.api.paper_summary.v1` | paper DB aggregate + layer counts |
| DataCoverage | `quantlab.api.data_coverage.v1` | warehouse datasets (counts/dates only) |
| AuditSummary | `quantlab.api.audit_summary.v1` | paper audit + publisher grade counts |

`ReadOnlyQueryAPI.schemas()` returns the full schema registry with units and null semantics;
`write_schema_doc(path)` writes the markdown reference.

## Units and null semantics

* Money: CNY numbers (`*_cny`); ratios: decimal fractions (`0.01 = 1%`); dates `YYYY-MM-DD`;
  timestamps UTC ISO-8601 ending `Z`.
* `null`: unavailable/unknown/not yet observed — never 0 or fabricated. Empty lists are valid
  results. Missing accounts return `None` (404 in a future API), not an error stack.
* SQLite is opened with `mode=ro`; no write/execution method exists on the API class.

## Pagination, filter, time-range, sort

All list methods return `{schema, data_layer|layer, items, n_items, total, page:{limit, offset,
total, has_more}, filters, sort, read_only, null_semantics}`. Supported filters include
account/account_type/status/mode, trading date ranges, forward provenance/strategy/target
range; sort accepts allowed fields with `-` prefix for descending (invalid sort raises
`ValueError`).

## Historical vs forward separation

* Forward observations always come from `forward.sqlite` and carry
  `data_layer=FORWARD_OBSERVATION`; pending realized returns are `null`.
* Paper/backtest records carry explicit `layer` (`FORWARD_PAPER` or `HISTORICAL_REPLAY`);
  `PaperSummary.layer_counts` and `run_mode_counts` keep modes separate.
* Research domains are labelled `RESEARCH_EXPLORATORY`; replay is never mixed into forward
  evidence, and `forward_evidence_separated` is always `true`.

Tests: `tests/unit/test_phase7_1_dashboard_webapi.py` (3 tests) cover all 14 schemas, read-only
file-hash invariance, filters/pagination/sort/time-range, null semantics, forward vs replay
separation and schema doc generation.
