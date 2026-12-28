# Local Model Registry (Phase 3.5)

Module: `src/quantlab/models/registry.py`; CLI `quantlab model list|show|compare`; root `artifacts/models/`.

## Record fields
`model_id, name, type, version, algorithm, selected_factors, factor_versions, factor_weights, train_start/end, validation_start/end, data_version, implementation_fingerprint, parameters, metrics, risk_exposure, bias_audit, status, created_at, config_path, model_file, model_file_sha256, results_path, review_path, known_defects, notes, lineage, status_history`.

## Statuses & governance
`experimental | validated_historical | shadow | rejected | archived`.
- Registration never auto-promotes based on metrics; default is `experimental`.
- Status change requires explicit `set_status(model_id, version, status, reason=...)` with non-empty reason; status history retained.
- Versions immutable: re-registering same `(model_id, version)` raises (`bump version`); archived records retained, never deleted.
- `compare` aligns metrics across models; `show` prints reproduction info (data version, implementation fingerprint, factors/versions/weights, windows, model file sha256, known defects, status history).

## Model files / untrusted input
Optional payload JSON must match an allowed schema (`quantlab.ml_alpha_model.v1`, `quantlab.alpha.signal_snapshot.v1`, `quantlab.phase3_5.model_metadata.v1`), ML payload feature/scaler lengths validated, path-traversal/symlink rejected, checksum recorded and verified on load (`ModelRegistryError` on mismatch). No pickle loading.

## Seeding
`scripts/phase35_seed_registry.py` registers matrix models from artifacts: historical exploratory models are `experimental`; pre-remediation min-float-cap pre reference is `rejected` (survivorship bias); frozen shadow candidates are registered as `shadow` with explicit reason (true prospective count 0, proof pending).

## Tests
Versioning/duplicate rejection, explicit status reason, archive, untrusted schema rejection, payload tamper detection, path traversal rejection.
