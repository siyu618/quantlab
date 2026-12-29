# Alpha Library (Phase 6.8)

Code: `src/quantlab/phase6/alpha_library.py`; CLI extends existing `alpha` app: `quantlab alpha list|show|compare|family|lineage|candidates|rejected|leaderboard|register [--json]`; storage `phase6.sqlite` tables `alphas` (versioned immutable payloads) and `alpha_events` (append-only lifecycle log).

## Lifecycle
`DRAFT → REGISTERED → SCREENED → RESEARCHED → REJECTED | INCONCLUSIVE → SHADOW_CANDIDATE → SHADOW_RUNNING → FORWARD_VALIDATED → DEPRECATED → ARCHIVED`.
- Invalid transitions rejected; events record from/to status + reason.
- `FORWARD_VALIDATED` requires `forward_evidence.true_prospective_count > 0` AND an evidence reference/observations; otherwise raises. Historical exploration can never auto-promote; there is no auto-promotion path anywhere.
- No live trading/broker integration exists.

## Metadata fields
`alpha_id`, `version`, `name`, `formula`, `economic_rationale`, `family`, `hypothesis`, `source_papers`, `source_research`, `creation_date`, `required_data`, `required_operators`, `IC`, `RankIC`, `ICIR`, `HAC_t`, `annual_return`, `Sharpe`, `drawdown`, `turnover`, `cost`, `capacity`, `exposure`, `correlation`, `neutralized_performance`, `quality_gate`, `robustness_result`, `trial_count`, `statistical_adjustment`, `forward_observation`, `known_risks`, `status`, `content_hash`.

`register_from_research --research-id <id>` extracts real metrics from the completed Spec V2 report (headline metrics, rank IC table, QG, attribution, robustness, multiple testing), counts trial ledger events for the study, and moves lifecycle only to `RESEARCHED` / `INCONCLUSIVE` / `REJECTED` — never forward. Source hypothesis/papers can be attached.

## Leaderboard (dimensions separated)
`quantlab alpha leaderboard --dimension predictive|independence|tradability|stability|data_quality|forward_evidence`:
- **predictive**: RankIC, ICIR, HAC t, significance, multiple-testing availability
- **independence**: residual/neutralized performance, correlation, exposure availability
- **tradability**: annual return, Sharpe, drawdown, turnover, cost, capacity (model-conditional)
- **stability**: robustness evidence
- **data_quality**: QG overall/failed/inconclusive checks
- **forward_evidence**: true prospective count (0 → score 0; historical exploration never counts)

The response reports all six dimension scores for every alpha and ranks by the requested dimension; no single composite hides failures and ranking by return alone is not provided. `alpha compare --alphas id1,id2` shows separated dimensions and metrics.

## Preserved records
`alpha candidates`, `alpha rejected`, `alpha family`, `alpha lineage` (events + chain alpha→research→hypothesis→papers). Rejected/inconclusive alphas are never deleted. Existing legacy `alpha list` keys (`combiners`, `ml_algorithms`, `factor_selection`) remain for backward compatibility; `alpha list` additionally returns `alphas`.

## Tests
`test_alpha_library_lifecycle_no_auto_forward_promotion_and_leaderboard`: DRAFT→...→RESEARCHED, blocked FORWARD_VALIDATED without evidence (from RESEARCHED and SHADOW_RUNNING), allowed with real evidence (count>0+ref), rejected alpha preserved, register_from_research creates non-forward record, leaderboard dimension separation, lineage events. CLI test covers register/list/show/family/lineage/candidates/rejected/leaderboard/compare.
