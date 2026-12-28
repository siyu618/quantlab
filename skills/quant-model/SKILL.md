---
name: quant-model
description: Use when asked to list, inspect, compare, reproduce, archive or audit registered models in the local quantlab Phase 3.5 Model Registry.
---

# quant-model — Model Registry

Code: `src/quantlab/models/registry.py`; root `artifacts/models/` (`registry.json`, `<model_id>/<version>/record.json`, optional schema-validated checksum-verified `payload.json`).

## Rules
- Record fields: model_id, name, type, version, algorithm, selected factors + versions/weights, training/validation windows, data_version, implementation_fingerprint, parameters, metrics, risk exposure, bias audit, status, created_at, config/model/results/review paths, known defects, status history.
- Statuses: `experimental`, `validated_historical`, `shadow`, `rejected`, `archived`.
- Never auto-promote on high Sharpe; status changes require `set_status(..., reason=...)` with explicit reason and are logged.
- Versions immutable (duplicate register rejected; bump version); reject untrusted payload schema/checksum/symlink/path traversal.
- `model show` prints reproduction info; `model compare` aligns metrics.

## Commands
```bash
uv run quantlab model list --json
uv run quantlab model show <model_id> [--version V] --json
uv run quantlab model compare model_a,model_b@1.0.0 --json
uv run python scripts/phase35_seed_registry.py
```
Docs: `docs/MODEL_REGISTRY.md`.
