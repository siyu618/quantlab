# Reproducibility (Phase 4.1)

## Identities recorded

- **Spec hash** (`spec_v2.spec_hash`): canonical validated spec (ignores `_config_path`, plan/hash metadata).
- **Plan hash** (`compiler._plan_hash`): stable over plan version, spec hash, data version, topological
  order, node operator/version/deps/effective params (excluding volatile cache keys/cache preview),
  experiment plan entries, parameter binding trace. Same spec + same compiler semantics → same plan hash
  across YAML vs stored-JSON round-trips and code/cache state changes.
- **Config hash**: engine `PortfolioConfig.config_hash()` per experiment.
- **Input/data version**: warehouse `compute_data_version` (`dv_2718f96460ed` for all real studies;
  compiler rejects mismatch unless explicitly allowed).
- **Code fingerprints**: per-component hashes of source files (`expression`, `transform`, `engine`,
  `analytics`, `validation`, `report`) recorded on artifacts/cache keys; plus `scripts/phase41_source_hash.py`
  freezes platform source hash (`src/quantlab`, `scripts`, `skills`) for blind-test verification.
- **Runtime**: run summary records elapsed seconds, peak RSS MB, per-stage timings, node cached/computed
  counts, artifact id map; registry records git commit/runtime env at registration.

## Determinism & cache contract

Deterministic engine runs (same code + config + data version + seed → identical metrics/NAV/trades),
feature/transform deterministic numpy evaluation, canonical JSON/report bytes, content-addressed
artifacts/cache. Report regeneration from payload is byte-identical. Cache reuse is automatic via
lineage keys; `--force` recomputes all nodes; `--resume` reuses valid cache entries.

## Reproduction classes (Phase 4 P1 fix)

`quantlab.engine.registry.reproduce_research` returns one of:

| Class | Meaning |
|---|---|
| `IDENTICAL` | required artifacts present, valid, baseline success, all experiment metric/NAV/order/record comparisons exact and report bytes identical |
| `NUMERICALLY_EQUIVALENT` | same within declared tolerance (abs 1e-9 + rel 1e-7 for metrics/NAV; report payload equal ignoring plan/spec hash metadata) |
| `DIFFERENT` | comparisons exceed tolerance or report payload differs materially |
| `MISSING_ARTIFACT` | any necessary baseline artifact (plan/run_summary/report/lineage artifact/experiment record) missing/unverifiable — never classified identical |
| `INVALID` | plan/spec hash mismatch, experiment status invalid, or legacy V1 full recompute request |
| `FAILED` | reproduction run failed / baseline run status not COMPLETED |

Modes are separated and full recompute never overwrites baseline:

- `--mode cache_verification`: compiles registered spec, executes with cache into
  `artifacts/research/phase4_1/reproductions/<id>/cache` (baseline untouched); expected
  `nodes_computed=0`; compares baseline vs reproduced experiment records and report payload.
- `--mode report`: regenerates report from stored payload into `.../reproductions/<id>/report`;
  compares bytes/payload; no backtests.
- `--mode full`: uncached recompute (`force=true`) in isolated store under
  `artifacts/research/phase4_1/reproductions/<id>/full` (read-only symlink to historical overlay
  `research/phase3_5` only); compares with baseline; baseline report unchanged.

Legacy V1 `agent/runner.reproduce_study` uses the same classification labels: missing artifacts →
`MISSING_ARTIFACT`; fresh recompute of V1 plan → `INVALID`; report regeneration byte comparison →
`IDENTICAL`/`DIFFERENT`.

## Tolerance declaration (set before comparison)

- Migration 001/002: metric abs 1e-9 + rel 1e-7; daily parquet max abs 1e-6 with exact NaN pattern;
  deterministic selections/trades expected exact. See `docs/research/001_002_migration_report.md`.
- Reproduce: same tolerances; exact string/date/config-hash equality required for `IDENTICAL`.

## Commands

```bash
uv run quantlab research reproduce --id <id> --mode cache_verification --json
uv run quantlab research reproduce --id <id> --mode report --json
uv run quantlab research reproduce --id <id> --mode full --json
uv run quantlab artifact verify --json
uv run python scripts/phase41_source_hash.py --json
```
