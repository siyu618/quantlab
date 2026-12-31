# Web API Reference — `/api/v1`

Read-only JSON API served by FastAPI. Interactive docs: `/api/docs` (local,
self-contained HTML endpoint index with inline CSS and no scripts/CDNs, so it
works under the strict CSP); `/api/redoc` returns 307 → `/api/docs`. Schema:
`/api/openapi.json`. All endpoints are `GET`; any `POST/PUT/PATCH/DELETE` returns
HTTP 405 with `{"error":{"code":"read_only_violation", ...}}`. Unknown `/api/*`
paths return a 404 error envelope with the resolved `data_mode`/`replay_window`.
Bind address is always `127.0.0.1`.

## Request conventions

* **Data mode:** header `X-QuantLab-Mode: FORWARD_PAPER | HISTORICAL_REPLAY | DEMO`
  (or query `?mode=`). Default = server default (CLI `--mode` / `--demo`).
* **Replay window (HISTORICAL_REPLAY only):** header
  `X-QuantLab-Replay-Window: 60d | 250d` or query `?replay_window=`.
  Invalid mode/window → HTTP 400 `invalid_request`.
* **Pagination:** `limit` (bounded per endpoint, typically ≤200/500) and `offset`
  (≥0); responses include `page: {limit, offset, total, has_more, page}`.
* **Sorting:** `sort=field` or `sort=-field` (descending); field allowlist per
  endpoint; invalid → HTTP 400 `invalid_request`.
* **Time range:** ISO dates `YYYY-MM-DD` query params validated with regex; invalid
  → HTTP 422 `validation_error`.
* **Units:** money CNY floats; returns decimal fractions (`0.0123` = +1.23%);
  NAV ratio; dates `YYYY-MM-DD`; timestamps UTC ISO-8601 `Z`; market timezone
  `Asia/Shanghai`; `query_time_cst` provided alongside UTC.
* **Null semantics:** `null` = unavailable/unknown/not yet generated — never 0.
* **Dev CORS:** only when `--dev`; explicit origins from `QUANTLAB_WEB_DEV_ORIGINS`
  (default loopback Vite origins), no wildcard.
* **CSV:** `format=csv` supported on positions (`/positions`,
  `/accounts/{id}/positions`) with UTF-8 BOM, allowlisted columns and spreadsheet
  formula-injection guard (leading `= + - @ tab CR` cells prefixed with `'`,
  numeric strings unaffected). CSV export ignores JSON pagination and enforces a
  fixed safe cap of 10,000 rows; response headers `X-Export-Row-Cap`,
  `X-Export-Rows`, `X-Export-Truncated`, `X-Data-Mode` report the cap/result.
  JSON pagination `limit` keeps `<= 1000`.

## Response envelope

Every 200 response includes:

```json
{
  "data_mode": "FORWARD_PAPER",
  "data_mode_label": "FORWARD_PAPER",
  "replay_window": null,
  "data_version": "dv_e724ee24c92f",
  "latest_trading_day": "2026-12-29",
  "latest_stock_date": "2026-12-29",
  "latest_index_date": "2026-12-29",
  "data_updated_at": "2026-12-29T14:26:11+00:00",
  "artifact_version": "FORWARD_PAPER:60d:…",
  "read_only": true,
  "query_time": "2026-12-30T06:18:00.435173Z",
  "query_time_cst": "2026-12-30T14:18:00.435173+08:00",
  "market_timezone": "Asia/Shanghai",
  "source": "paper.sqlite (read-only)",
  "as_of": "2026-12-29"
}
```

DEMO responses add `"synthetic_demo": true` and `"demo_label"`.

## Error envelope

```json
{
  "error": {"code": "account_not_found", "message": "account 'X' not found", "detail": {"id": "X"}, "status": 404},
  "status": 404,
  "data_mode": "FORWARD_PAPER",
  "query_time": "2026-12-30T06:18:00Z",
  "query_time_cst": "2026-12-30T14:18:00+08:00",
  "market_timezone": "Asia/Shanghai"
}
```

Codes: `validation_error` (422), `invalid_request`/`invalid_*` (400),
`*_not_found`/`document_not_available` (404), `read_only_violation` (405),
`internal_error` (500). Security headers on every response:
`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy:
no-referrer`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; HTML responses
also carry CSP; API `Cache-Control: no-store`.

## Endpoint catalogue

### Meta / overview

| Method & path | Description | Key params |
|---|---|---|
| `GET /api/v1/meta/context` | mode labels, default mode, latest dates, data version, system state, version | — |
| `GET /api/v1/meta/schemas` | Phase 7.1 domain schema registry + null semantics | — |
| `GET /api/v1/meta/cache` | in-process cache stats (hits/misses/entries), TTL, key dimensions | — |
| `GET /api/v1/overview` | Overview KPIs, NAV series, ranking, comparison, tasks, findings, issues, alerts | `range=1M|3M|6M|1Y|YTD|ALL`, optional `accounts=a,b` (tradable only) |

### Paper trading

| Endpoint | Description | Filters / params |
|---|---|---|
| `GET /accounts` | account summaries (tradable + benchmark) | `portfolio=tradable|benchmark`, `account_type`, `status`, `q`, `sort`, `limit`, `offset` |
| `GET /accounts/{account_id}` | full account detail incl. reconciliation, counts, latest risk/alerts (pending-start risk metrics are null) | — (404 if missing) |
| `GET /accounts/{account_id}/positions` | positions for account; `format=csv` export | `q`, `industry`, `profit=positive|negative`, `valuation_status`, `frozen`, `include_zero`, `sort`, `limit`, `offset`, `format` |
| `GET /accounts/{account_id}/performance` | NAV series + benchmark_nav | `start`, `end`, `range=1M|3M|6M|1Y|YTD|ALL` |
| `GET /accounts/{account_id}/attribution` | attribution latest + history | `date` |
| `GET /accounts/{account_id}/risk` | latest risk snapshot + alerts | `start`, `end` |
| `GET /accounts/{account_id}/ledger` | ledger events for account | `event_type`, `start`, `end`, pagination |
| `GET /positions` | all positions, enriched name/industry, facets, summary; `format=csv` | same filters as above |
| `GET /orders` | order list + status_counts | `account_id`, `status`, `side`, `symbol`, `start`, `end`, `q`, `sort`, pagination |
| `GET /orders/{order_id}` | order + events + trades + signal + timeline | — |
| `GET /trades` | simulated fills + SQL summary totals | `account_id`, `side`, `symbol`, `start`, `end`, `q`, `sort`, pagination |
| `GET /ledger` | ledger events, event type counts, reconciliation | `account_id`, `event_type`, `start`, `end`, `q`, `sort`, pagination |
| `GET /reconciliation` | reconciliation checks only | `account_id` |
| `GET /attribution` | attribution for selected/default (first tradable) account; `NO_PRIOR_DAY`/pending accounts return null PnL/residual/components/reconciliation with `decomposition_available=false` | `account_id`, `date`, pagination |
| `GET /risk` | risk snapshots + alerts + accounts + methodology; `PENDING_START`/no-NAV accounts return null metrics with `pending_start=true`, `metrics_status=PENDING_START_NOT_GENERATED` (never placeholder zeros) | `account_id`, `start`, `end`, `latest_only`, pagination |

### Forward validation

| Endpoint | Description | Params |
|---|---|---|
| `GET /forward` (alias `/forward/summary`) | split outcome metrics, strategies, separation, evaluation policy | — |
| `GET /forward/strategies` | strategy metadata + counts | — |
| `GET /forward/observations` | observation rows (no payload paths) | `provenance`, `strategy_id`, `status`, `start`, `end`, `q`, `sort`, pagination |
| `GET /forward/observations/{observation_id}` | detail + timeline + events + strategy info | — |
| `GET /forward/performance` | daily new predictions, cumulative valid observations, forward return curve, distribution; cross-section N/A when immature | — |

### Alpha library

| Endpoint | Description | Params |
|---|---|---|
| `GET /factors` | 64 registered factors merged with 2016–2025 metrics (nulls when absent) | `q`, `family`, `lifecycle`, `quality`, `sort`, pagination |
| `GET /factors/{factor_id}` | 16 detail sections + raw metrics | — |
| `GET /factors/compare` | 2–5 factors: metric table, signal correlation heatmap, pairwise similarity, yearly IC overlay; return-correlation/Top-N overlap N/A | `ids=a,b[,c…]` |
| `GET /alphas` | Phase 6 alpha candidates with primary-metric pending-confirmation logic | `q`, `status`, `family`, `sort`, pagination |
| `GET /alphas/{alpha_id}` | single alpha candidate detail | — |

### Research center

| Endpoint | Description | Params |
|---|---|---|
| `GET /research` | KPIs, refuted hypotheses, budget usage | — |
| `GET /research/studies`, `/research/studies/{study_id}` | studies list/detail (V2 engine + V1 agent) | `q`, `status`, `origin`, `sort`, pagination |
| `GET /research/hypotheses`, `/research/hypotheses/{id}` (alias `/hypotheses`) | hypotheses + relations/critic reviews/events | `q`, `status`, `refuted=true`, `sort`, pagination |
| `GET /research/gaps`, `/research/gaps/{id}` (alias `/gaps`) | research gaps | `q`, `gap_type`, `status`, `sort`, pagination |
| `GET /research/memory`, `/research/memory/{id}` (alias `/memory`) | research memory + relations | `q`, `kind`, `stage`, `factor`, pagination |
| `GET /research/reviews`, `/research/reviews/{id}` | critic + independent reviews | `q`, `stage`, `verdict`, `source_type`, pagination |
| `GET /research/ledger` | budgets, trial families, trial events, V1 attempts | `limit`, `offset` |

### Experiments

| Endpoint | Description | Params |
|---|---|---|
| `GET /experiments` | backtest runs (88) with layer split, facets, group descriptions | `q`, `layer=HISTORICAL_EXPLORATORY|HISTORICAL_VALIDATION`, `strategy`, `data_version`, `sort`, pagination |
| `GET /experiments/{run_id}` | detail: metrics_full, nav (normalized, sampled), config, data_quality, summary_markdown, artifacts | — |
| `GET /experiments/compare` | 2–6 runs: comparability warnings, parameter/metric/window/definition diffs, artifacts matrix, NAV overlay | `ids=a,b[,…]` |

### Papers

| Endpoint | Description | Params |
|---|---|---|
| `GET /papers` | paper registry list with evidence/comparison/linked counts | `q`, `status`, `topic`, `sort`, pagination |
| `GET /papers/{paper_id}` | detail sections + evidence + comparisons + formulas | — |
| `GET /papers/{paper_id}/evidence` | paginated evidence | `evidence_type`, pagination |
| `GET /papers/{document_id}/document` | controlled PDF by registry document ID only | — (404 when unavailable / traversal) |

### Data center

| Endpoint | Description | Params |
|---|---|---|
| `GET /data/overview` (alias `/datasets/overview`) | warehouse KPIs, readiness, recent runs, dataset preview | — |
| `GET /datasets` | all datasets + readiness/coverage/gaps counts + logical concept map | `q`, `group`, `status`, pagination |
| `GET /datasets/{name}`, `/datasets/{name}/coverage` | dataset detail / partitions sample + calendar | name `[a-z_]+` |
| `GET /datasets/gaps` | known data gaps | `dataset`, `q`, pagination |
| `GET /datasets/quality` | validation reports, disclosures, readiness details, calendar, gap summary | — |
| `GET /datasets/versions`, `/datasets/versions/diff` | data versions; manifest diff | `from`, `to` (404 if unknown) |
| `GET /datasets/failures`, `/datasets/provider-latency`, `/datasets/suspension-classification` | partial jobs/run errors/readiness issues; provider latency; suspension/missing classification | — |
| `GET /market/stocks`, `/market/indexes` | stock registry search; index catalogue | `q`, `exchange`, `board`, `industry`, `sort`, pagination |
| `GET /market/stocks/{symbol}/bars` | single-symbol daily bars, backend filtered/paginated, MA, qfq/hfq | symbol 6 digits; `start`, `end`, `limit≤500`, `offset`, `order=asc|desc`, `adjust=none|qfq|hfq`, `ma=5,10,20,60` |
| `GET /market/indexes/{symbol}/bars` | index daily bars | symbol 6 digits, same range/limit/order |

### Operations / health / scheduler / backups / parity / search

| Endpoint | Description | Params |
|---|---|---|
| `GET /operations` (alias `/operations/overview`) | combined ops overview (health states, latest run, scheduler, backup, parity, logs) | — |
| `GET /operations/daily-runs`, `/operations/daily-runs/{run_id}` | run list / 17-step detail | `status`, `start`, `end`, `q`, pagination |
| `GET /operations/scheduler` (alias `/scheduler`) | configured vs actually installed state, heartbeat, lock, next plan, doctor, log tail | — |
| `GET /operations/logs` (alias `/logs`), `/operations/trace/{trace_id}` | sanitized structured logs + trace timeline, filtered to the active data mode (records tagged `record_mode`; unknown/global telemetry retained; returns `mode_filter`, `filtered_out_by_mode`, `total_records_in_file`) | `q`, `level`, `component`, `event`, `trace_id`, `run_id`, `sort`, pagination |
| `GET /health` (alias `/operations/health`) | health areas (data, stock/index, corporate actions, forward, paper, reconciliation, scheduler, backup) + metrics; backup section uses hash-only manifest verification (`verification_mode: hash_only_manifest`), never opens backup SQLite | `section=all|data|forward|paper|scheduler|account` |
| `GET /backups` (alias `/operations/backups`) | backup list, manifest verification (hash-only, no backup SQLite open, file/sidecar mtimes untouched), integrity issues, restore drill record | — |
| `GET /parity` (alias `/operations/parity`) | L1–L10 matrix, regression scope, engines, before/after tables, root causes, disclosures | — |
| `GET /search` | grouped global search | `q` (1–120 chars), `types=a,b`, `limit≤20` |

## Examples

```bash
# real forward paper (read-only)
curl --noproxy '*' -H 'X-QuantLab-Mode: FORWARD_PAPER' http://127.0.0.1:8787/api/v1/overview?range=3M

# historical replay 60d
curl --noproxy '*' -H 'X-QuantLab-Mode: HISTORICAL_REPLAY' -H 'X-QuantLab-Replay-Window: 60d' \
  'http://127.0.0.1:8787/api/v1/positions?limit=5&profit=negative'

# isolated synthetic DEMO
curl --noproxy '*' -H 'X-QuantLab-Mode: DEMO' http://127.0.0.1:8787/api/v1/forward

# positions CSV export
curl --noproxy '*' -H 'X-QuantLab-Mode: HISTORICAL_REPLAY' -o positions.csv \
  'http://127.0.0.1:8787/api/v1/positions?format=csv&limit=500'

# write attempt → 405 read_only_violation
curl --noproxy '*' -X POST http://127.0.0.1:8787/api/v1/accounts
```

## Caching

In-process TTL cache keyed by mode + replay window + source DB/artifact fingerprint
(size/mtime incl. WAL sidecars) + endpoint params. Responses are `Cache-Control:
no-store` to browsers while the server caches domain payloads internally (15 s
default; metadata/health 20–60 s; storage walk 300 s). Cache stats at
`/api/v1/meta/cache`.

## Read-only & validation constraints

* No endpoint accepts a filesystem path, SQL string, URL to fetch, PDF path, or
  arbitrary document ID outside the paper registry.
* Symbol parameters require 6 digits; dataset names `[a-z_]+`; dates `YYYY-MM-DD`;
  enums validated by FastAPI `pattern=`; pagination bounds enforced.
* Backup files and production DBs are never written; health/backups verify backup
  manifests by hashing only (no SQLite open). Opening read-only SQLite with
  empty/absent WAL uses `immutable=1` to avoid creating `-shm/-wal` sidecars; the
  WAL-aware URI is also used by `operations/backup.py` internal reads.
* Market bars endpoints return both `available_range` (full dataset min/max/rows)
  and `filtered_range` (requested window), so a filtered window is never mistaken
  for the dataset's total coverage.
* Added stricter metadata containment: paper document/comparison/formula files and
  backtest run artifact directories must resolve inside their configured roots.

## Phase 8.3 — separate execution API layer

The Phase 8.3 assistant/job/notification endpoints live under `/api/v1/auth`,
`/api/v1/assistant`, `/api/v1/jobs`, `/api/v1/notifications` and are **hidden from the
read-only OpenAPI** (`/api/docs` remains the read-only API reference). They never change
the read-only GET endpoints or production data DBs.

* `GET /api/v1/auth/bootstrap` issues a local HMAC session cookie and CSRF token.
* All writes require `X-QuantLab-CSRF`, pass Host/Origin loopback allow-list, and are
  limited to 256 KiB (enforced while streaming request chunks). Read-only routes still
  return 405 `read_only_violation` for non-safe methods.
* Notifications and job/plan/event bytes carry `data_mode` / `query_time`; DEMO adds
  `synthetic_demo: true`. Artifacts are addressed only by job/artifact IDs with resolved
  path containment; HTML is served as an attachment with sandbox CSP.
* Direct `POST /api/v1/jobs` with `plan_id` is rejected (`409 plan_approval_required`);
  only explicit plan approval submits plan jobs. BACKTEST/RESEARCH specs are validated
  and budget-capped server-side (30 configs / 20,480 MB / 3,600 s).
* Route details: `docs/AGENT_GATEWAY.md`, `docs/JOB_CENTER.md`,
  `docs/NOTIFICATION_CENTER.md`, `docs/PHASE8_3_RESULTS.md`.
