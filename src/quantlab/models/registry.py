"""Local model registry: versioned records, explicit statuses, integrity checks.

Rules enforced in code:
* models are **never** auto-promoted (registering metrics does not change
  status; status changes require an explicit ``set_status`` call with a reason);
* model ids / versions must be safe slug strings; paths never escape the
  registry directory;
* model payload files are schema-validated and checksum-verified; untrusted
  payloads (unknown schema, checksum mismatch, path traversal, symlink/outside
  root) are rejected;
* the full record (data ranges, model file reference, config/factors/results,
  review, known defects) is retained; archived records are kept, not deleted.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

MODEL_STATUSES = (
    "experimental",
    "validated_historical",
    "shadow",
    "rejected",
    "archived",
)

_SLUG = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,80}$")
_ALLOWED_PAYLOAD_SCHEMAS = {
    "quantlab.ml_alpha_model.v1",
    "quantlab.alpha.signal_snapshot.v1",
    "quantlab.phase3_5.model_metadata.v1",
}


class ModelRegistryError(Exception):
    """Raised for invalid records, untrusted files or registry violations."""


def _now_iso() -> str:
    return dt.datetime.now(dt.UTC).isoformat()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


@dataclass
class ModelRecord:
    model_id: str
    name: str
    type: str  # alpha_model | ml_alpha_model | risk_model | portfolio_strategy | benchmark
    version: str
    algorithm: str
    selected_factors: list[str] = field(default_factory=list)
    factor_versions: dict[str, str] = field(default_factory=dict)
    factor_weights: dict[str, float] = field(default_factory=dict)
    train_start: str | None = None
    train_end: str | None = None
    validation_start: str | None = None
    validation_end: str | None = None
    data_version: str = ""
    implementation_fingerprint: str = ""
    parameters: dict[str, Any] = field(default_factory=dict)
    metrics: dict[str, Any] = field(default_factory=dict)
    risk_exposure: dict[str, Any] = field(default_factory=dict)
    bias_audit: dict[str, Any] = field(default_factory=dict)
    status: str = "experimental"
    created_at: str = ""
    config_path: str | None = None
    model_file: str | None = None
    model_file_sha256: str | None = None
    results_path: str | None = None
    review_path: str | None = None
    known_defects: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    lineage: dict[str, Any] = field(default_factory=dict)
    status_history: list[dict[str, Any]] = field(default_factory=list)

    def validate(self) -> None:
        if not _SLUG.match(str(self.model_id)):
            raise ModelRegistryError(f"invalid model_id {self.model_id!r}")
        if not _SLUG.match(str(self.version)):
            raise ModelRegistryError(f"invalid version {self.version!r}")
        if self.status not in MODEL_STATUSES:
            raise ModelRegistryError(f"invalid status {self.status!r}")
        if not self.data_version:
            raise ModelRegistryError("data_version is required")
        if not self.implementation_fingerprint:
            raise ModelRegistryError("implementation_fingerprint is required")
        for k in list(self.factor_weights.keys()):
            if not isinstance(self.factor_weights[k], (int, float)):
                raise ModelRegistryError(f"non-numeric factor weight {k}")
        if self.model_file is not None:
            p = Path(self.model_file)
            if p.is_absolute():
                raise ModelRegistryError("model_file must be registry-relative")
            if ".." in p.parts:
                raise ModelRegistryError("model_file path traversal rejected")
        for opt in (self.config_path, self.results_path, self.review_path):
            if opt is not None:
                p = Path(opt)
                if p.is_absolute() or ".." in p.parts:
                    raise ModelRegistryError(f"path must be registry-relative: {opt}")

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ModelRegistry:
    def __init__(self, artifacts_dir: Path | str) -> None:
        self.root = Path(artifacts_dir) / "models"
        self.root.mkdir(parents=True, exist_ok=True)
        self.index_path = self.root / "registry.json"
        if not self.index_path.exists():
            self._write_index({"schema": "quantlab.model_registry.v1", "models": {}})

    def _record_path(self, model_id: str, version: str) -> Path:
        if not _SLUG.match(model_id) or not _SLUG.match(version):
            raise ModelRegistryError("invalid model_id/version slug")
        rec_dir = self.root / model_id / version
        # ensure resolved path stays inside registry root
        resolved = rec_dir.resolve()
        root_resolved = self.root.resolve()
        if root_resolved not in resolved.parents and resolved != root_resolved:
            raise ModelRegistryError("model path escapes registry root")
        return rec_dir / "record.json"

    def _write_index(self, payload: dict[str, Any]) -> None:
        tmp = self.index_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(self.index_path)

    def _load_index(self) -> dict[str, Any]:
        if not self.index_path.exists():
            return {"schema": "quantlab.model_registry.v1", "models": {}}
        return json.loads(self.index_path.read_text(encoding="utf-8"))

    def _update_index(self, rec: ModelRecord) -> None:
        idx = self._load_index()
        models = idx.setdefault("models", {})
        models.setdefault(rec.model_id, {})[rec.version] = {
            "status": rec.status,
            "type": rec.type,
            "algorithm": rec.algorithm,
            "created_at": rec.created_at,
            "path": f"{rec.model_id}/{rec.version}/record.json",
        }
        self._write_index(idx)

    def register(
        self,
        record: ModelRecord,
        *,
        payload: dict[str, Any] | None = None,
        overwrite: bool = False,
    ) -> dict[str, Any]:
        if record.status not in MODEL_STATUSES:
            raise ModelRegistryError(f"invalid status {record.status!r}")
        if not record.created_at:
            record.created_at = _now_iso()
        if record.status != "experimental" and not record.status_history:
            record.status_history = [
                {
                    "status": record.status,
                    "at": record.created_at,
                    "reason": "explicit initial status at registration",
                    "actor": "explicit",
                }
            ]
        record.validate()
        rec_path = self._record_path(record.model_id, record.version)
        if rec_path.exists() and not overwrite:
            raise ModelRegistryError(
                f"model {record.model_id}@{record.version} already exists (immutable version; bump version)"
            )
        rec_dir = rec_path.parent
        rec_dir.mkdir(parents=True, exist_ok=True)
        if payload is not None:
            schema = payload.get("schema")
            if not isinstance(payload, dict) or schema not in _ALLOWED_PAYLOAD_SCHEMAS:
                raise ModelRegistryError(
                    f"untrusted model payload schema {schema!r}; allowed: {sorted(_ALLOWED_PAYLOAD_SCHEMAS)}"
                )
            if ".." in str(record.model_id) or "/" in str(record.model_id):
                raise ModelRegistryError("invalid model id")
            payload_path = rec_dir / "payload.json"
            # verify optional self-hash before accepting
            if schema == "quantlab.ml_alpha_model.v1":
                # schema/coeff/scaler shape sanity
                for k in ("algorithm", "feature_names", "scaler_mean", "scaler_std"):
                    if k not in payload:
                        raise ModelRegistryError(f"ML payload missing {k}")
                fm = payload.get("feature_names") or []
                sm = payload.get("scaler_mean") or []
                if len(fm) != len(sm):
                    raise ModelRegistryError("ML payload feature/scaler length mismatch")
            text = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True)
            tmp = payload_path.with_suffix(".json.tmp")
            tmp.write_text(text, encoding="utf-8")
            tmp.replace(payload_path)
            # reject symlink payload
            if payload_path.is_symlink():
                raise ModelRegistryError("symlink model payload rejected")
            record.model_file = f"{record.model_id}/{record.version}/payload.json"
            record.model_file_sha256 = _sha256_file(payload_path)
        tmp = rec_path.with_suffix(".json.tmp")
        tmp.write_text(
            json.dumps(record.to_dict(), ensure_ascii=False, indent=2, sort_keys=True),
            encoding="utf-8",
        )
        tmp.replace(rec_path)
        self._update_index(record)
        return record.to_dict()

    def load_record(self, model_id: str, version: str | None = None) -> ModelRecord:
        idx = self._load_index()
        versions = idx.get("models", {}).get(model_id)
        if not versions:
            raise ModelRegistryError(f"unknown model {model_id!r}")
        ver = version
        if ver is None:
            # latest by created_at then version string
            candidates = []
            for v in versions:
                p = self._record_path(model_id, v)
                if p.exists():
                    d = json.loads(p.read_text(encoding="utf-8"))
                    candidates.append((str(d.get("created_at") or ""), v))
            if not candidates:
                raise ModelRegistryError(f"no records for model {model_id!r}")
            ver = sorted(candidates)[-1][1]
        p = self._record_path(model_id, ver)
        if not p.exists():
            raise ModelRegistryError(f"record missing for {model_id}@{ver}")
        data = json.loads(p.read_text(encoding="utf-8"))
        allowed = set(ModelRecord.__dataclass_fields__)
        return ModelRecord(**{k: v for k, v in data.items() if k in allowed})

    def load_payload(self, model_id: str, version: str | None = None) -> dict[str, Any]:
        rec = self.load_record(model_id, version)
        if not rec.model_file:
            raise ModelRegistryError(f"model {rec.model_id}@{rec.version} has no payload file")
        path = (self.root / rec.model_file).resolve()
        root_resolved = self.root.resolve()
        if root_resolved not in path.parents:
            raise ModelRegistryError("payload path escapes registry root")
        if path.is_symlink() or not path.is_file():
            raise ModelRegistryError("payload file missing or symlink rejected")
        sha = _sha256_file(path)
        if rec.model_file_sha256 and sha != rec.model_file_sha256:
            raise ModelRegistryError(
                f"payload checksum mismatch for {rec.model_id}@{rec.version}: untrusted file"
            )
        payload = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(payload, dict) or payload.get("schema") not in _ALLOWED_PAYLOAD_SCHEMAS:
            raise ModelRegistryError("untrusted payload schema")
        return payload

    def list_models(
        self,
        *,
        status: str | None = None,
        model_type: str | None = None,
        model_id: str | None = None,
    ) -> list[dict[str, Any]]:
        idx = self._load_index()
        out = []
        for mid, versions in sorted(idx.get("models", {}).items()):
            if model_id and mid != model_id:
                continue
            for ver in sorted(versions):
                p = self._record_path(mid, ver)
                if not p.exists():
                    continue
                d = json.loads(p.read_text(encoding="utf-8"))
                if status and d.get("status") != status:
                    continue
                if model_type and d.get("type") != model_type:
                    continue
                out.append(d)
        return sorted(out, key=lambda d: (d.get("model_id", ""), d.get("version", "")))

    def compare(self, refs: list[tuple[str, str | None]]) -> dict[str, Any]:
        rows = []
        for mid, ver in refs:
            rec = self.load_record(mid, ver)
            rows.append(
                {
                    "model_id": rec.model_id,
                    "version": rec.version,
                    "name": rec.name,
                    "type": rec.type,
                    "status": rec.status,
                    "created_at": rec.created_at,
                    "metrics": rec.metrics,
                    "risk_exposure": rec.risk_exposure,
                    "bias_audit_overall": rec.bias_audit.get("overall_level") if isinstance(rec.bias_audit, dict) else None,
                    "known_defects": rec.known_defects,
                }
            )
        keys = sorted({k for r in rows for k in (r.get("metrics") or {})})
        return {"models": rows, "metric_keys": keys}

    def set_status(
        self,
        model_id: str,
        version: str,
        status: str,
        *,
        reason: str,
        actor: str = "explicit",
    ) -> dict[str, Any]:
        if status not in MODEL_STATUSES:
            raise ModelRegistryError(f"invalid status {status!r}")
        if not reason or not reason.strip():
            raise ModelRegistryError("explicit non-empty reason required for status change")
        rec = self.load_record(model_id, version)
        rec.status = status
        rec.status_history.append(
            {"status": status, "at": _now_iso(), "reason": reason, "actor": actor}
        )
        rec.validate()
        p = self._record_path(model_id, version)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(rec.to_dict(), ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
        tmp.replace(p)
        self._update_index(rec)
        return rec.to_dict()

    def archive(self, model_id: str, version: str, *, reason: str) -> dict[str, Any]:
        return self.set_status(model_id, version, "archived", reason=reason)

    def reproduce_info(self, model_id: str, version: str | None = None) -> dict[str, Any]:
        rec = self.load_record(model_id, version)
        return {
            "model_id": rec.model_id,
            "version": rec.version,
            "type": rec.type,
            "algorithm": rec.algorithm,
            "data_version": rec.data_version,
            "implementation_fingerprint": rec.implementation_fingerprint,
            "selected_factors": rec.selected_factors,
            "factor_versions": rec.factor_versions,
            "factor_weights": rec.factor_weights,
            "parameters": rec.parameters,
            "train_window": [rec.train_start, rec.train_end],
            "validation_window": [rec.validation_start, rec.validation_end],
            "config_path": rec.config_path,
            "model_file": rec.model_file,
            "model_file_sha256": rec.model_file_sha256,
            "results_path": rec.results_path,
            "known_defects": rec.known_defects,
            "status": rec.status,
            "status_history": rec.status_history,
            "reproduction_note": (
                "Use the recorded data_version, implementation_fingerprint, factor versions/weights and "
                "training/validation windows; model files are schema-validated and checksum-verified."
            ),
        }
