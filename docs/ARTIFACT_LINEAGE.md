# Artifact Lineage & Cache (Phase 4.1)

Implementation: `src/quantlab/engine/lineage.py`; SQLite `artifacts/research/phase4_1/lineage.sqlite`;
files `artifacts/research/phase4_1/artifacts/<kind>/<artifact_id>.<ext>`.

## Artifact record

Every artifact stores: `artifact_id`, `kind`, `content_hash` (sha256 of canonical bytes: sorted-key
JSON, deterministic parquet file bytes, or npy), `path`, `producer_operator`, `producer_version`,
`inputs` (sorted input artifact ids), `data_version`, `config_hash`, `code_fingerprint`,
`schema_version` (`phase4_1_artifact_v1`), `created_at`, `metadata` (node id, plan/runtime cache key,
feature expression/stats, etc.), `status`.

Lineage trace covers: Input Dataset (`load_market_data` manifest) → Universe summary → Feature matrices
(daily dense npy) → Transform matrices (signal-grid npy) → Signals → Target/Actual Portfolio
(experiment record; daily NAV, trades, orders, rejected orders artifacts wired as inputs) → Metrics →
Analytics (IC/quantile series, attribution, exposure, multiple testing) → Validation (truncation test,
bias audit, benchmark audits) → Quality Gate → Report → Memory. Every `run_summary.json` maps node ids →
artifact ids.

## Cache entries and invalidation

`cache_entries(cache_key → artifact_id, node_type)` maps compiled node cache keys (`lineage.cache_key`)
to artifacts; `lookup_node` validates the artifact hash/schema on every lookup and removes invalid
entries (events log `cache_invalidated`). Cache key components: operator id+version, effective params,
input node keys/artifact ids, data version, config hash, per-component code fingerprint, seed,
adjustment version, trading-rule version, schema version. Verified behaviour (tests +
`tests/unit/test_phase4_1_engine.py`):

- **Cost change** (1x→2x): feature/transform/analytics artifacts reused; experiment/downstream invalidated.
- **Factor expression window change** (20→60): feature artifact invalidated, plus transform/signal/
  experiment/IC downstream invalidated.
- **Benchmark change** (csi500→csi300): experiment artifact reused (strategy NAV/metrics unchanged);
  benchmark/report artifacts change.
- **Report style change** (title): only report node recomputed (analytics/validation/experiment cached;
  `nodes_computed <= 2`).
- **Seed change**: experiment cache invalidated (seed in key); deterministic strategy results identical,
  random benchmark changes.
- **Code change**: per-component fingerprints (`expression`, `transform`, `engine`, `analytics`,
  `validation`, `report`) invalidate only affected layers (report edits do not invalidate backtests).

## Missing / corrupted detection & recovery

`verify_artifact` checks registry record, file existence, recomputed content hash and parseability;
`verify_all` returns `{ok, n_artifacts, n_ok, missing, corrupted, results}`. Cache lookup returns
`None` on missing/corrupted artifacts (recorded as event) so the executor recomputes and overwrites
with verified content; missing report artifacts are detected by reproduction (`MISSING_ARTIFACT`).

## CLI

```bash
uv run quantlab artifact list [--kind K] --json
uv run quantlab artifact show --id <artifact_id> --json
uv run quantlab artifact lineage --id <artifact_id> --json
uv run quantlab artifact verify --json
```
