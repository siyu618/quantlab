# Phase 8 Data Mapping

Every field shown in the web workspace maps to a real read-only source below, or is
explicitly shown as `—` / N/A (never fabricated, never shown as 0). All paths are
relative to the configured `--data-dir` / `--artifacts-dir`. Modes:
`FORWARD_PAPER` uses production DBs; `HISTORICAL_REPLAY` substitutes
`artifacts/paper/replay/phase7_{60d|250d}/paper.sqlite`; `DEMO` uses the isolated
in-memory synthetic dataset (`src/quantlab/web/services/demo.py`), never production DBs.

## Global / meta

| UI field | Source | Null / N/A semantics |
|---|---|---|
| data mode | request header `X-QuantLab-Mode` / URL `?mode=` / CLI default | invalid mode → HTTP 400 `invalid_request` |
| latest complete trading day | `min(latest_stock_date, latest_index_date)` from warehouse `dataset_files` (`WorkspaceContext.latest_complete_trading_day`) | used for `latest_trading_day` in base envelope/meta context/topbar and Health data card/metrics; per-dataset actual dates remain `latest_stock_date`/`latest_index_date`; partial updates never advance the complete-day marker; null if either dataset missing |
| timestamps | API UTC ISO-8601 (`Z`/`+00:00`); frontend `fmtDateTime` treats naive warehouse timestamps as UTC before converting to `Asia/Shanghai` | displays e.g. `2026-12-30 22:54:00` CST for UTC `14:54` |
| data version | `data/meta.sqlite` `data_versions.version_id` latest by created_at | null if meta DB missing |
| latest trading day (data) | `dataset_files MAX(max_date)` where dataset=`stock_bars` | null if no warehouse |
| latest index date | `dataset_files` `index_bars.max_date` | null |
| data updated time | `dataset_files MAX(updated_at)` / latest `data_versions.created_at` | null |
| system state | `quantlab.operations.health.collect_health` (health page) or lightweight `quick_system_state` (header) | `UNKNOWN` when unreadable |
| freshness indicator | compares latest stock date to Asia/Shanghai calendar date + system state | waiting when data date < today; degraded on DEGRADED/FAILED |
| query time / query_time_cst | server UTC now / Asia/Shanghai ISO | always present |
| data mode label / replay window | `config.MODE_LABELS`, `ModeContext` | replay window only in HISTORICAL_REPLAY |

## Overview (`GET /api/v1/overview`)

| UI field | Source | Null semantics |
|---|---|---|
| simulated total assets | sum of latest `nav_history.total_equity` for tradable `accounts.account_type='PAPER'`; accounts without NAV history contribute their recorded `accounts.total_equity` (initial capital). Benchmark accounts (`B001`, `B002` / `BENCHMARK_THEORETICAL`) excluded | never includes benchmarks |
| initial capital | sum of `accounts.initial_capital` for tradable accounts (7 × 1,000,000 = 7,000,000 in FORWARD_PAPER) | — |
| aggregation method | generated string listing tradable count and excluded benchmark accounts | always present |
| today PnL / daily return | latest `nav_history.daily_pnl` / `daily_return` summed over tradable accounts for the latest date present | null when no NAV history (`PENDING_START`) — distinct from a recorded 0.0 |
| cumulative return | total assets / initial capital − 1 when NAV history exists | null when no history |
| strategy mean return | mean of tradable accounts' `nav − 1` | null when none have history |
| relative CSI500 / EW excess | aggregate cumulative return − CSI500 (`B002`) / theoretical EW (`B001`) cumulative return over selected range | null when either side unavailable |
| current max drawdown | min `drawdown` of aggregate NAV series | null when no series |
| worst account max drawdown | min of per-account `max_drawdown` (from `nav_history.drawdown`, or computed peak-to-trough if absent) | null |
| active strategy count | tradable accounts with `status='ACTIVE'` | 0 when all `PENDING_START` (status counts shown) |
| NAV series (aggregate/strategies) | `paper.sqlite nav_history` (`nav`, `daily_return`, `drawdown`, `total_equity`, `available_cash`, `market_value`) filtered by range 1M/3M/6M/1Y/YTD/ALL | `series.available=false` + reason when no history; forward shows honest empty chart |
| CSI500 / EW benchmark | `nav_history` rows of `B002` (`csi500_index`) and `B001` (`theoretical_ew_market`) | omitted when no history |
| daily PnL bars / drawdown curve | aggregate of tradable accounts' `nav_history.daily_pnl` / computed aggregate drawdown | empty state when no history |
| capital utilisation | `1 − Σavailable_cash / Σtotal_equity`; cash ratio = `Σavailable_cash / Σtotal_equity` | null per date without data |
| ranking / comparison table | per tradable account: `accounts.*`, latest `nav_history`, `positions` count, risk snapshot `turnover`, risk alerts/status | `—` for ungenerated metrics; benchmark rows never included |
| recent tasks | `paper.sqlite daily_runs` latest 5 (`run_id`, `run_date`, `status`, timestamps, `data_version`) | empty list if none |
| research findings | `research/phase6/phase6.sqlite` hypotheses (latest version) + `research/phase4_1/engine.sqlite` study summaries | empty if missing |
| data quality issues | readiness report `artifacts/paper/readiness/readiness_*.json` + `data/meta.sqlite gaps` | empty if none |
| risk alerts | `paper.sqlite risk_alerts` latest (mapped severity/rule/value/threshold/message) | empty list = no alerts |

## Paper Trading

### Accounts (`/accounts`, `/accounts/{id}`)
| Field | Source |
|---|---|
| account_id, strategy_id, strategy_version, strategy_content_hash, account_type, name, benchmark_id, currency, status, inception_date, current_trading_date, protocol_version, rebalance_frequency, rebalance_every_n, last_rebalance_signal_date, last_target_hash, config_json, created_at, updated_at | `paper.sqlite accounts` |
| initial_capital, total_equity, nav, available/frozen/unsettled cash, market_value, realized/unrealized PnL, total_cost, accumulated_dividend | `accounts` (decimals → JSON floats; null-safe) |
| daily_return / daily_pnl | latest `nav_history` row; null when no NAV history (PENDING_START) even if account column holds 0.00 |
| cumulative_return | `nav − 1` only when NAV history exists; else null |
| max_drawdown, nav_points, performance start/end | `nav_history.drawdown` min, or computed peak-to-trough from `nav` |
| holdings_count | count `positions` with `total_quantity > 0` |
| cash_ratio | `available_cash / total_equity` |
| turnover | latest `risk_snapshots.metrics.turnover`; null when PENDING_START or no snapshot |
| risk_state | `BLOCKED` if `RECONCILIATION_BLOCKED`; `PENDING_START`; `ALERT` if alerts; `NORMAL` if risk snapshot exists; else `UNKNOWN` |
| counts | `positions`, `orders`, `trades`, `ledger`, `risk_alerts`, `track_a_eval` row counts |
| reconciliation | computed from `accounts` + `ledger` + `nav_history` (see Ledger) |
| latest_risk / latest_alerts | latest `risk_snapshots` payload + `risk_alerts` |

### Positions (`/positions`, `/accounts/{id}/positions?format=csv`)
| Field | Source |
|---|---|
| account_id, symbol, total/available/frozen/today_buy quantity, average_cost, cost_basis, last_price, last_valid_price, market_value, target_weight, actual_weight, unrealized_pnl, realized_pnl, holding_days, entry_date, last_trade_date, valuation_status, suspension_status, delisting_status, stale_days, price_as_of, updated_at | `positions` |
| name, industry, exchange, board | `data/standardized/stock_list` + latest `industry_csrc` (current classification) |
| unrealized_pnl_pct | `unrealized_pnl / (average_cost × quantity)` (null if denominator 0) |
| is_frozen | `frozen_quantity > 0 or today_buy_quantity > 0` |
| filters | backend: account_id, q (symbol/name/account), industry, profit sign, valuation_status, frozen; sort allowlist; pagination |
| CSV export | allowlisted columns, UTF-8 BOM, formula-injection guard, 10,000-row cap reported via `X-Export-*` headers; filename `positions_{mode}.csv` |

### Orders (`/orders`, `/orders/{id}`)
`orders` fields: order_id, account_id, prediction_id, symbol, side, requested/filled/remaining quantity, reference_price, average_fill_price, order_type, submitted_at, target_execution_time, status, reject_reason, cost, source_signal, trading_date, broker_model, target_weight, meta_json, timestamps. Detail adds `order_events` timeline, related `trades`, and `paper_predictions` signal metadata (strategy, signal/target dates, data version, mode, content hash, frozen_at, target weight for that symbol). Missing order → 404 `order_not_found`.

### Trades (`/trades`), Ledger (`/ledger`, `/reconciliation`)
* Trades: `trades` rows (quantity, price, notional, commission, stamp duty, transfer fee, slippage cost, impact cost, total cost, executed_at, broker_model) + SQL-computed summary totals over the same filters. Note "local simulation fills; never real broker fills".
* Ledger: `ledger` rows (event_type, symbol, quantity, price, amount, fee, cash_before/cash_after, position_before/after, order_id, trade_id, source_event, detail_json) + event_type counts.
* Reconciliation: per-account checks — latest ledger `cash_after` vs `accounts.available_cash`; cash chain continuity (`cash_before` vs previous `cash_after`); duplicate ledger idempotency keys; equity identity `total_equity = available + frozen + unsettled + market_value`; latest `nav_history` nav/equity vs account. Accounts with no NAV history report `nav_history_generated: false` (not a mismatch).

### Attribution (`/attribution`)
| Field | Source |
|---|---|
| actual_daily_pnl, components.security_selection, market_return_contribution, transaction_cost, slippage, corporate_action, delisting_loss, residual | `attribution.payload_json` |
| non-additive cash_drag_vs_benchmark, overnight_pnl, intraday_pnl, benchmark_return, gross_exposure_prev, cash_weight_prev, unfilled_order_pnl | `payload.informational_non_additive` (shown separately, never summed with additive components) |
| per-symbol contributions + name/industry | `payload.per_symbol` enriched with current stock/industry lookup |
| industry contribution | aggregation of per-symbol contribution by current industry — labelled "current classification, not PIT" |
| history chart | recent `attribution` rows per account |
| NO_PRIOR_DAY | first day under protocol: components empty, residual = daily PnL; UI shows explanatory note and `—` for missing components |

### Risk (`/risk`)
Source: `risk_snapshots.payload_json.metrics` (latest per account; optional date range) + `risk_alerts`. Fields: current/max drawdown, max single-name weight, position count, cash ratio, gross exposure, turnover, frozen cash, suspended exposure, stale valuation count/ratio, industry exposure, liquidity exposure, rolling vol 20d annualized, annualized Sharpe, transaction cost today, total equity, daily/cumulative return, `unavailable_fields` list. Annualized vol/Sharpe are null when <20 daily observations (`INSUFFICIENT_HISTORY`) and displayed `—` with explicit note; industry exposure absent → N/A; liquidity `UNKNOWN` shown as-is (localized label). PENDING_START/no-NAV accounts: all metric values null, `pending_start=true`, `metrics_status=PENDING_START_NOT_GENERATED`, no alerts. Account summaries/detail likewise return `cash_ratio`, `turnover`, `max_drawdown`, `daily_return`, `cumulative_return` null with `metrics_pending=true` (never placeholder 100%); factual initial cash/total equity/holdings remain real numbers. Accounts and Risk therefore agree on `—` for pending accounts.

## Forward Validation (`/forward`, `/forward/observations`, `/forward/performance`)

| Field | Source |
|---|---|
| metrics | `forward.sqlite` observations + evaluations + evaluation_attempts via shared `count_forward_outcomes` (same logic as runtime export fix) |
| valid realised returns | TRUE_PROSPECTIVE + latest state EVALUATED + finite plausible return + no conflicting duplicates; legacy INSUFFICIENT_DATA / BACKFILLED excluded |
| daily new true predictions | observations grouped by `signal_date` and `provenance` |
| cumulative valid observations | valid observations grouped by `target_execution_date` |
| forward return curve | cumulative mean of valid realised returns ordered by evaluation date |
| prediction return distribution | per-observation valid realised returns |
| rolling Rank IC, IC decay, hit rate, signal stability | NOT AVAILABLE for forward until matured Track A cross-section evaluations exist (`cross_section.available=false`, explicit reason; sample-size warning shown). DEMO provides synthetic series labelled DEMO. |
| observation rows/detail | observations fields (ids, strategy, signal/target dates/times, data cutoff, generated/persistence timestamps, provenance, lifecycle, proof grade derived from publication_confirmations/computed_at, content hash, source hashes, evaluation status, realised_return (null if pending), insufficient reason) + timeline computed from real timestamps + `events` + strategy metadata. `payload_path` absolute paths are never returned. |
| proof grades | `PERSISTENCE_CONFIRMED_V3` only when `publication_confirmations.confirmed` + proof level; `LEGACY_V2` when computed_at exists; `LEGACY_V1` bare record; `INVALID` when provenance/lifecycle INVALID |
| sample sufficiency | `annualized_metrics_available=false`; annualized Sharpe/return/significance not displayed |

## Alpha Library (`/factors`, `/factors/{id}`, `/factors/compare`, `/alphas`)

* Registry: `quantlab.factors.registry.list_all_factors()` (64 built-ins; definition, formula, description, hypothesis/rationale, required fields, parameters, lookback, direction, version, implementation hash, source).
* Metrics: `artifacts/research/phase3_5/factor_metrics.parquet` (all 64: rank_ic_5d, rank_icir_5d, rank_ic_hac_t/p, q_value_bh_5d, coverage, decile turnover, correlation pairs, monotonicity, yearly Rank IC, style rank corr, industry R², incremental IC approx, estimated roundtrip cost, bias audit checks/status).
  * `artifacts/research/phase3_5/factor_correlation.parquet` (64×64 weekly cross-sectional signal correlation) → max correlation + compare heatmap/pairwise signal similarity.
  * `artifacts/research/res_factor_library_2016_2025/factor_summary.json` (39 factors) → detailed IC by horizon + monthly mean series, quantile 5/10 groups, decay horizons, turnover estimates; `library_summary.parquet` → annualized turnover/cost drag.
  * `factor_screening.json` → screening notes/layer/data version.
* 16 detail sections: definition/formula, source paper (theme-linked `papers/registry.sqlite` ids), dependencies, expression/implementation, research history, IC time series (yearly + monthly for detailed factors), rolling IC (**N/A** — no persisted per-factor rolling series; reason shown), quantile returns, monotonicity, style exposure (market-cap/industry neutralisation **UNAVAILABLE** — no historical PIT exposures), cost sensitivity (model-conditional), correlation, independent predictive ability (approx. incremental IC, not causal orthogonal alpha), forward validation (**NOT_FORWARD_VALIDATED** — no per-factor true prospective records), limitations (bias checks, caveats), linked alphas/studies/experiments/papers.
* Compare: correlation heatmap (signal correlation), pairwise correlation + signal similarity (`1−|corr|`), yearly IC overlay. **Factor return correlation N/A** (no persisted per-factor return series; not recomputed in web). **Top-N holdings overlap N/A** (requires PIT holdings snapshots). Honest unavailable panels shown.
* Alpha candidates (`research/phase6/phase6.sqlite alphas` + `alpha_events`): current unique 18 records with `primary_metric_status=PENDING_CONFIRMATION` unless explicit `primary_signal_id`/`primary_factor_id`; never defaults to first Rank IC metric. Forward validation count 0 unless recorded.

## Research Center (`/research/*`)

| Tab | Source |
|---|---|
| KPIs | computed from engine/V1 studies, phase6 hypotheses, 91 gaps, budgets, forward pending count (from `forward.sqlite`) |
| Studies | `research/phase4_1/engine.sqlite research_versions` latest per research_id + `runs` (summary_json acceptance/quality gate/experiments/results) and `research/phase4/research.sqlite studies/runs/reviews` (V1 agent studies); detail adds spec, versions, runs, latest results, reviews, relations/links to papers/hypotheses/alphas |
| Hypotheses | `phase6.sqlite hypotheses` latest per id + `hypothesis_events` + `critic_reviews`; refuted (REJECTED) highlighted; relations: parent → DERIVED_FROM, linked study result → SUPPORTS/CONTRADICTS (by real hypothesis status), hypothesis→study EXTENDS, alpha→hypothesis DERIVED_FROM, factor USES_FACTOR, version history SUPERSEDES, plus critic reviews |
| Gaps | `phase6.sqlite gaps` (priority, confidence, cost, type, status, affected factors, required data, possible explanations, evidence refs, sources) |
| Memory | `research/phase4/research.sqlite memory_items` + `memory_relations` (SUPPORTS/EXTENDS/DEPENDS_ON/CONTRADICTS etc.) with linked items |
| Review | `phase6.sqlite critic_reviews` (pre/post) + `research.sqlite reviews` (V1 independent reviewer) |
| Trial Ledger | `phase6.sqlite trial_families`, `trial_events`, `budgets` + `research.sqlite experiment_attempts` |

All research is EXPLORATORY (2016–2025 history already viewed).

## Experiments (`/experiments`, `/experiments/{id}`, `/experiments/compare`)

* Source: `data/meta.sqlite portfolio_runs` (88 runs) merged with `artifacts/backtests/<run_id>` dirs; metrics/config from `config_json`/`metrics_json`; artifacts presence/sizes from `artifacts/backtests/<run_id>` allowlist; detail adds full metrics (`strategy`, `benchmark_metrics`, `comparison`, monthly/yearly returns), `nav.parquet` normalized to first day = 1.0 (downsampled), data_quality.json, summary.md, config.
* Layers: `HISTORICAL_EXPLORATORY` (research backtests) and `HISTORICAL_VALIDATION` (run ids matching repro/frozen_valid/reference/baseline/verify hints); `REAL_FORWARD` and `SIMULATED_ACCOUNTS` are summary-only cards linking to `/forward` and replay `/paper` — never merged into backtest rows.
* Compare (2–6): parameter diff (differing config keys), metric diff, window diff, definition diff (strategy/top_n/data_version/cost model/layer), per-run artifact presence matrix, normalized NAV overlay (up to 250 sampled points), comparability warnings when window/definition/data version/cost model/top-N/layer differ. Unknown run → 400 `invalid_request`.

## Papers (`/papers`, `/papers/{id}`, `/papers/{id}/evidence`, `/papers/{id}/document`)

* Registry: `artifacts/papers/registry.sqlite` (`papers`, `paper_versions`, `evidence`), knowledge graph `knowledge.sqlite` (`entities`, `relations`), understanding `artifacts/papers/understanding/{id}.json`, formulas `artifacts/papers/formulas/{id}/*.json`, comparison `artifacts/papers/comparisons/{id}.json`.
* Sections: core question, economic rationale, math formulas (KaTeX only when formula string contains LaTeX commands; mixed prose formulas rendered exactly as text — never mis-rendered), original method fields (universe, sorting, holding period, costs, statistical tests, etc. with claim type + status + evidence ids), local factor expression + assumptions/capability gaps, data gaps (missing fields, capability gaps, QuantLab caveats), original results (clearly labelled original market/sample), A-share results (QuantLab cross-market exploratory headline metrics + comparison status counts), difference analysis (paper claim vs local value/status/reason + honesty note), evidence pages (page numbers, section, table/equation, verbatim excerpt sanitized, verification), limitations, linked studies (engine research_ids by paper prefix), linked entities.
* PDF: `/api/v1/papers/{document_id}/document` where `document_id` is a registry `paper_id`; `local_file` must resolve inside `artifacts/papers/files` and be a PDF. Invalid/traversal/blocked → 404 JSON error. No path parameter exists. Papers with `NO_FILE` (e.g., amihud_2002) show document unavailable.

## Data Center (`/data/overview`, `/datasets*`, `/market*`)

| Field / view | Source |
|---|---|
| warehouse KPIs | `meta.sqlite dataset_files` (rows/files/min/max/updated), latest `data_versions`, `stock_list` parquet row count, index symbols from `standardized/index_bars/symbol=*.parquet`, storage via filesystem stat walk (cached 300 s), readiness report latest |
| dataset list (19 actual datasets) | `dataset_files` grouped by dataset: adj_factors, delistings, etf_bars, etf_dividends, float_shares_daily, index_bars, index_constituents, industry_csrc, industry_sw, limit_status, name_changes, share_capital, st_status, stock_bars, stock_dividends, stock_list, suspensions, trade_calendar, trading_status_history; logical concepts map corporate_actions / market_cap / industry |
| coverage/readiness | latest `artifacts/paper/readiness/readiness_*.json` (datasets stock_bars/index_bars/corporate_actions/trade_calendar, calendar validation); per-dataset partitions sample from `dataset_files` |
| updates / versions | `data_versions` manifests; version diff compares dataset rows/min/max/sha between two versions (ADDED/REMOVED/CHANGED/UNCHANGED); recent `runs` |
| gaps | `meta.sqlite gaps` (dataset, code, message, recorded_at) — known data gaps, never substituted |
| quality | `validation_reports` (id/created/status/errors/warnings only; report paths not exposed) + readiness calendar + data quality disclosures |
| failures | non-succeeded `jobs` + `runs` errors + validation failures + readiness issues + `task_checkpoints` status counts |
| provider latency | aggregated `provenance` (`provider`, `source_function`, count, avg/max `latency_s`, errors) |
| suspension/missing | readiness stock/index counts + `suspensions` sample + classification rules + ST/limit disclosure |
| stock search | `standardized/stock_list` (+ current industry_csrc); current lookup registry only, not historical universe membership |
| stock bars | single symbol `standardized/stock_bars/symbol={6-digit}.parquet` read via Polars, backend date filter/sort/pagination (limit ≤500), optional `adj_factors/symbol=...parquet` `hfq_factor` for qfq/hfq (qfq = hfq / latest factor; unavailable note when factor file missing), MA5/10/20/60 on chosen close, source; amount/volume/pct/turnover as stored |
| index bars | `standardized/index_bars/symbol={6-digit}.parquet` (price index; 000905 excludes dividends) |

## Operations (`/operations*`, `/health`, `/scheduler`, `/backups`, `/parity`)

| Tab / field | Source |
|---|---|
| overview | lightweight aggregate: health quick state, latest daily run, scheduler installed/heartbeat, backups latest, parity status, recent logs/errors |
| daily pipeline | `paper.sqlite daily_runs` + `run_steps` (17 steps; mapped UI status SUCCESS/RUNNING/WAITING/FAILED/BLOCKED/SKIPPED/DEGRADED); inputs/outputs JSON sanitized; current step = first failed/blocked/running/last success; duration sum of step elapsed; data version from run/meta; protocol; retries |
| scheduler | `artifacts/paper/reports/scheduler_status.json`, `scheduler_doctor.json`, `artifacts/paper/scheduler/heartbeat.json` (and lock file if present); configured vs `launchd_plist_installed`; installed state NEVER inferred from config; auto-update switch read-only from recorded config; lock holder pid/acquired_at (hostname not exposed); consecutive failures from recent `daily_runs` |
| logs | `artifacts/logs/operations.jsonl` newest 5000 lines scanned, filtered to active data mode (inferred from record `mode` or run-id prefix `day_historical_replay`/`day_forward_paper`; unknown/global telemetry retained; `filtered_out_by_mode` reported), filters level/component/event/trace/run/q, pagination, sanitized; trace timeline from same file |
| health | `collect_health` (read-only DataStore + read-only PaperStore; cached 20 s) plus readiness details (including `trade_calendar.calendar`: ok, n_dates, min_date, max_date, last_trading_day_2026, first_trading_day_2027, issues), forward metrics, paper summary, account reconciliation, scheduler, backup state (hash-only manifest verification); metric paths redacted. Health data card exposes `latest_trading_day` (complete day), `latest_stock_date`, `latest_index_date`; stock/index areas expose `actual_latest_date` from warehouse meta alongside readiness `latest_date`; metrics `latest_trading_day` is the complete day |
| backups | `artifacts/backups/*/manifest.json` + manifest file SHA-256 verification with hashlib (backup SQLite is NOT opened; `verify_backup(verify_sqlite=False)` / `verification_mode=hash_only_manifest`); legacy manifests flagged legacy_format; restore drill shown only if a persisted drill result exists, otherwise documented production drill reference instead of re-running |
| parity | `configs/web/parity_reference.json` transcribed from documented real isolated-copy parity runs (`docs/EXECUTION_PARITY.md`); L1–L10 matrix, independent reference vs legacy engine, 60d after-fix full PASS, 250d independent L1–L5 PARTIAL (after-fix full NOT re-run), legacy engine NOT full parity; before/after 60d tables; pre-fix 60d/250d divergence tables; root causes; disclosures. Raw temporary parity artifacts are not committed (`raw_artifacts_available=false`) |

## Round-3 corrections

* **Factor quantile detail:** real `factor_summary.json` groups use the key
  `quantile` (1..N), not `group`; API now maps `quantile` (fallback `group`) to
  `group` + `label` (`Q1..Q10`) and returns `h5_g10` before `h5_g5`; UI defaults to
  the 10-group table and renders all 10 bars with `Q1..Q10` labels and a 5/10
  group toggle.
* **Forward latest evaluation state:** when no evaluation/attempt row exists yet,
  `latest_evaluation_state_by_strategy` falls back to the observation
  `lifecycle_status` (e.g. `PENDING`, `WAITING_FOR_DATA`) instead of null.
* **Attribution `NO_PRIOR_DAY`:** `actual_daily_pnl_cny`, `residual_cny`, all
  components and reconciliation are null and `decomposition_available=false`
  (history rows likewise null); never displayed as 0.
* **Market bars:** `available_range` reports the full dataset min/max/rows and
  `filtered_range` the requested window; UI bar-count / hint uses the filter,
  while the range context is honest about the dataset span.
* **Error envelope:** unknown `/api/*` paths return 404 `{error:{code:
  "not_found",...}}` with `data_mode`, `replay_window` (replay) like other errors.
* **Experiment compare parameters:** `parameter_all` lists every config key with
  `differs` bool and per-run values; `parameter_diff` remains the filtered subset.
  UI defaults to differences only and exposes a show-all toggle.

## Explicit N/A / unavailable catalogue

| Item | Reason | Display |
|---|---|---|
| forward annualized Sharpe/return/significance | insufficient independent observation days (currently 1) | not shown; explicit warning |
| forward rolling Rank IC, IC decay, hit rate, signal stability | no matured Track A cross-section evaluations | `—` / N/A panel with reason |
| forward valid realised returns | 9 TRUE_PROSPECTIVE pending; 9 BACKFILLED legacy INSUFFICIENT_DATA excluded | 0 valid (real recorded 0, not missing) |
| per-factor rolling IC series | no persisted artifact | N/A with reason |
| factor return correlation / Top-N overlap | requires per-factor return series / PIT holdings snapshots; not recomputed in web | N/A panels |
| factor forward validation | no per-factor true prospective records | NOT_FORWARD_VALIDATED |
| market-cap/industry neutralisation exposures | no historical PIT exposures; never backfilled | UNAVAILABLE |
| paper PDF for `amihud_2002` | `NO_FILE` / access blocked | document unavailable (`—`) |
| paper formula KaTeX for prose formulas | formula field mixes prose and math | exact text block; KaTeX only for LaTeX strings |
| risk annualized vol/Sharpe | <20 daily observations | null → `—` with `INSUFFICIENT_HISTORY` note |
| 250d after-fix full parity | not re-run | disclosed PARTIAL |
| legacy engine L1–L10 parity | engine-side L1–L5 not in preserved comparison artifact | NOT_FULL_PARITY |
| restore drill inside backup dir | not persisted in backup; documented drill only | note; not re-executed |
| ST status SH/BJ | unavailable historically (SZ covered) | unknown; never FALSE |
| limit prices / auction volume / calibrated impact | unavailable model gaps | recorded in data gaps disclosures |
