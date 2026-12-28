"""Research specification protocol: strict schema validation, statuses,
immutable plan versions and registration metadata.

See docs/RESEARCH_SPEC.md.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import subprocess
from pathlib import Path
from typing import Any

import yaml

from quantlab.agent.envelope import ErrorCode
from quantlab.agent.store import connect, decode_row, now_utc
from quantlab.errors import QuantlabError
from quantlab.timeutil import parse_date

STUDY_STATUSES = (
    "DRAFT", "REGISTERED", "RUNNING", "BLOCKED", "COMPLETED",
    "REVIEWED", "REJECTED", "INCONCLUSIVE", "ARCHIVED",
)
RESEARCH_STAGES = ("EXPLORATORY", "HISTORICAL_VALIDATION", "PROSPECTIVE")
PROCESS_STATES = STUDY_STATUSES  # process state is kept separate from conclusion

REQUIRED_FIELDS = (
    "research_id",
    "title",
    "research_question",
    "hypothesis",
    "null_hypothesis",
    "economic_rationale",
    "universe",
    "data_version",
    "data_cutoff",
    "required_datasets",
    "factor_definitions",
    "feature_transformations",
    "neutralization",
    "selection_rules",
    "portfolio_construction",
    "rebalance_frequency",
    "execution_model",
    "transaction_costs",
    "benchmark",
    "risk_constraints",
    "train_period",
    "validation_period",
    "test_period",
    "walk_forward",
    "robustness_tests",
    "statistical_tests",
    "acceptance_criteria",
    "rejection_criteria",
    "compute_budget",
    "max_experiments",
    "random_seed",
    "research_stage",
    "known_limitations",
)

# Typical object shapes for structured fields; strings/lists accepted where noted.
EXPECTED_TYPES: dict[str, tuple[type, ...]] = {
    "research_id": (str,),
    "title": (str,),
    "research_question": (str,),
    "hypothesis": (str, list),
    "null_hypothesis": (str, list),
    "economic_rationale": (str, list),
    "universe": (dict, str),
    "data_version": (str,),
    "data_cutoff": (str, dt.date),
    "required_datasets": (list, dict),
    "factor_definitions": (list, dict),
    "feature_transformations": (list, dict, str),
    "neutralization": (list, dict, str),
    "selection_rules": (dict, list, str),
    "portfolio_construction": (dict, str),
    "rebalance_frequency": (str,),
    "execution_model": (dict, str),
    "transaction_costs": (dict, str),
    "benchmark": (dict, list, str),
    "risk_constraints": (dict, list, str),
    "train_period": (dict, list, str),
    "validation_period": (dict, list, str),
    "test_period": (dict, list, str),
    "walk_forward": (dict, str, bool),
    "robustness_tests": (list, dict),
    "statistical_tests": (list, dict),
    "acceptance_criteria": (list, dict),
    "rejection_criteria": (list, dict),
    "compute_budget": (dict, str),
    "max_experiments": (int,),
    "random_seed": (int,),
    "research_stage": (str,),
    "known_limitations": (list, str),
}


class ResearchSpecError(QuantlabError):
    def __init__(self, message: str, *, code: str = ErrorCode.INVALID_SPEC, errors: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.errors = errors or [message]


def load_spec(path: Path | str) -> dict[str, Any]:
    p = Path(path)
    if not p.exists():
        raise ResearchSpecError(f"spec file not found: {p}", code=ErrorCode.SPEC_NOT_FOUND)
    text = p.read_text(encoding="utf-8")
    try:
        data = json.loads(text) if p.suffix.lower() == ".json" else yaml.safe_load(text)
    except Exception as exc:  # noqa: BLE001
        raise ResearchSpecError(f"cannot parse spec {p}: {exc}") from exc
    if not isinstance(data, dict):
        raise ResearchSpecError("spec root must be a mapping/object")
    data["_config_path"] = str(p)
    return data


def validate_spec(spec: dict[str, Any]) -> dict[str, Any]:
    """Strict schema validation; returns normalized copy or raises ResearchSpecError."""
    errors: list[str] = []
    if not isinstance(spec, dict):
        raise ResearchSpecError("spec must be a mapping")
    for field in REQUIRED_FIELDS:
        if field not in spec or spec.get(field) is None or (isinstance(spec.get(field), str) and not spec[field].strip()):
            errors.append(f"missing required field: {field}")
    for field, types in EXPECTED_TYPES.items():
        if field in spec and spec[field] is not None:
            if not isinstance(spec[field], types) or (isinstance(spec[field], bool) and bool not in types):
                errors.append(f"field {field} has wrong type {type(spec[field]).__name__}")
            if field == "research_id" and isinstance(spec[field], str):
                rid = spec[field].strip()
                if not rid or any(ch.isspace() for ch in rid) or "/" in rid:
                    errors.append("research_id must be a non-empty slug without whitespace or '/'")
    stage = spec.get("research_stage")
    if isinstance(stage, str):
        st = stage.upper()
        if st not in RESEARCH_STAGES:
            errors.append(f"research_stage must be one of {RESEARCH_STAGES}")
        else:
            spec["research_stage"] = st
    if isinstance(spec.get("data_cutoff"), dt.date):
        spec["data_cutoff"] = spec["data_cutoff"].isoformat()
    if isinstance(spec.get("data_cutoff"), str):
        try:
            parse_date(spec["data_cutoff"])
        except Exception:  # noqa: BLE001
            errors.append("data_cutoff must be an ISO date (YYYY-MM-DD)")
    me = spec.get("max_experiments")
    if isinstance(me, int) and me <= 0:
        errors.append("max_experiments must be >= 1")
    rs = spec.get("random_seed")
    if isinstance(rs, int) and rs < 0:
        errors.append("random_seed must be >= 0")
    if spec.get("research_stage") == "PROSPECTIVE" and not spec.get("prospective_protocol"):
        # PROSPECTIVE requires a documented true prospective setup; historical data alone cannot claim it.
        errors.append("PROSPECTIVE stage requires prospective_protocol describing generated_at/target_execution_date rules")
    if errors:
        raise ResearchSpecError("; ".join(errors), errors=errors)
    out = dict(spec)
    out.pop("_config_path", None)
    return out


def canonical_plan(spec: dict[str, Any]) -> dict[str, Any]:
    data = {k: v for k, v in spec.items() if not k.startswith("_") and k not in ("plan_hash", "version", "parent_version", "change_reason")}
    return data


def plan_hash(spec: dict[str, Any]) -> str:
    payload = json.dumps(canonical_plan(spec), ensure_ascii=False, sort_keys=True, default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def runtime_environment() -> dict[str, Any]:
    import platform
    import sys

    versions: dict[str, str] = {"python": sys.version.split()[0], "platform": platform.platform()}
    for mod in ("numpy", "polars", "pandas", "duckdb", "lightgbm", "sklearn", "yaml"):
        try:
            m = __import__(mod)
            versions[mod] = str(getattr(m, "__version__", "unknown"))
        except Exception:  # noqa: BLE001
            versions[mod] = "unavailable"
    try:
        import importlib.metadata as md

        versions["quantlab"] = md.version("quantlab")
    except Exception:  # noqa: BLE001
        versions["quantlab"] = "editable"
    return versions


def git_commit(cwd: Path | str | None = None) -> str | None:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "HEAD"], cwd=str(cwd) if cwd else None,
            capture_output=True, text=True, check=False, timeout=5,
        )
        return r.stdout.strip() or None
    except Exception:  # noqa: BLE001
        return None


def current_data_version(store: Any) -> str | None:
    try:
        return store.compute_data_version(record=False)
    except Exception:  # noqa: BLE001
        return None


def validate_against_store(spec: dict[str, Any], store: Any, *, check_data_version: bool = True) -> list[str]:
    """Cross-check spec against warehouse metadata; returns warnings/errors list."""
    issues: list[str] = []
    if check_data_version:
        dv = current_data_version(store)
        if dv and spec.get("data_version") and spec["data_version"] != dv:
            issues.append(f"data_version mismatch: spec={spec['data_version']} store={dv}")
    return issues


def register_spec(
    store: Any,
    spec: dict[str, Any],
    *,
    status: str = "REGISTERED",
    parent_version: int | None = None,
    change_reason: str | None = None,
    allow_status_update: bool = True,
) -> dict[str, Any]:
    """Register plan version. Registered versions are immutable.

    Re-registering identical content is idempotent.  Changed content for an
    existing registered version raises E_SPEC_IMMUTABLE unless a new version
    with parent_version + change_reason is supplied.
    """
    norm = validate_spec(spec)
    rid = norm["research_id"]
    if status not in STUDY_STATUSES:
        raise ResearchSpecError(f"invalid study status {status!r}")
    h = plan_hash(norm)
    conn = connect(store)
    try:
        existing = conn.execute(
            "SELECT * FROM plan_versions WHERE research_id=? ORDER BY version DESC LIMIT 1", (rid,)
        ).fetchone()
        study = conn.execute("SELECT * FROM studies WHERE research_id=?", (rid,)).fetchone()
        now = now_utc()
        if existing is None:
            version = 1
            if parent_version is not None:
                raise ResearchSpecError(
                    "parent_version supplied for a new research_id", code=ErrorCode.SPEC_VERSION_CONFLICT
                )
            conn.execute(
                """INSERT INTO plan_versions
                (research_id, version, status, plan_json, plan_hash, parent_version, change_reason,
                 registered_at, git_commit, data_version, runtime_env_json, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    rid, version, status if status != "DRAFT" else "DRAFT",
                    json.dumps(norm, ensure_ascii=False, sort_keys=True, default=str), h,
                    None, change_reason, now if status == "REGISTERED" else None,
                    git_commit(), norm.get("data_version"), json.dumps(runtime_environment()),
                    now, now,
                ),
            )
            conn.execute(
                """INSERT INTO studies
                (research_id, version, title, status, research_stage, current_plan_hash,
                 data_version, git_commit, config_path, parent_version, change_reason, created_at, updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    rid, version, norm["title"], status, norm["research_stage"], h,
                    norm.get("data_version"), git_commit(), spec.get("_config_path"),
                    None, change_reason, now, now,
                ),
            )
            conn.commit()
            return {
                "research_id": rid, "version": version, "plan_hash": h, "status": status,
                "created": True, "immutable": True, "registered_at": now if status == "REGISTERED" else None,
            }
        # existing plan version
        ex = decode_row(existing)
        assert ex is not None
        if ex["plan_hash"] == h:
            # identical content: idempotent; allow process status transition only if not changing plan
            if study is not None and status != study["status"] and allow_status_update:
                reg_at = ex.get("registered_at")
                if status == "REGISTERED" and not reg_at:
                    reg_at = now
                conn.execute(
                    "UPDATE studies SET status=?, updated_at=? WHERE research_id=?", (status, now, rid)
                )
                conn.execute(
                    "UPDATE plan_versions SET status=?, registered_at=?, updated_at=? WHERE research_id=? AND version=?",
                    (status, reg_at, now, rid, ex["version"]),
                )
                conn.commit()
            return {
                "research_id": rid, "version": int(ex["version"]), "plan_hash": h,
                "status": status, "created": False, "immutable": True,
                "registered_at": ex.get("registered_at"),
            }
        # content changed -> require new version with parent + reason
        if parent_version is None or not change_reason:
            raise ResearchSpecError(
                "registered plan is immutable; create a new version with parent_version and change_reason",
                code=ErrorCode.SPEC_IMMUTABLE,
            )
        if int(parent_version) != int(ex["version"]):
            raise ResearchSpecError(
                f"parent_version {parent_version} != latest version {ex['version']}",
                code=ErrorCode.SPEC_VERSION_CONFLICT,
            )
        if status not in ("DRAFT", "REGISTERED"):
            raise ResearchSpecError("new plan version must be DRAFT or REGISTERED")
        version = int(ex["version"]) + 1
        conn.execute(
            """INSERT INTO plan_versions
            (research_id, version, status, plan_json, plan_hash, parent_version, change_reason,
             registered_at, git_commit, data_version, runtime_env_json, created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                rid, version, status, json.dumps(norm, ensure_ascii=False, sort_keys=True, default=str),
                h, version - 1, change_reason, now if status == "REGISTERED" else None,
                git_commit(), norm.get("data_version"), json.dumps(runtime_environment()), now, now,
            ),
        )
        conn.execute(
            """UPDATE studies SET version=?, title=?, status=?, research_stage=?, current_plan_hash=?,
               data_version=?, git_commit=?, config_path=?, parent_version=?, change_reason=?, updated_at=?
               WHERE research_id=?""",
            (
                version, norm["title"], status, norm["research_stage"], h, norm.get("data_version"),
                git_commit(), spec.get("_config_path"), version - 1, change_reason, now, rid,
            ),
        )
        conn.commit()
        return {
            "research_id": rid, "version": version, "plan_hash": h, "status": status,
            "created": True, "immutable": True, "parent_version": version - 1,
            "change_reason": change_reason, "registered_at": now if status == "REGISTERED" else None,
        }
    finally:
        conn.close()


def load_study(store: Any, research_id: str, version: int | None = None) -> dict[str, Any]:
    conn = connect(store)
    try:
        if version is None:
            row = conn.execute(
                "SELECT * FROM plan_versions WHERE research_id=? ORDER BY version DESC LIMIT 1", (research_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM plan_versions WHERE research_id=? AND version=?", (research_id, version)
            ).fetchone()
        if row is None:
            raise ResearchSpecError(f"study/spec not found: {research_id}", code=ErrorCode.SPEC_NOT_FOUND)
        d = decode_row(row, ("plan_json", "runtime_env_json"))
        assert d is not None
        d["plan"] = d.pop("plan_json")
        d["runtime_env"] = d.pop("runtime_env_json")
        plan = d.get("plan") or {}
        d.setdefault("title", plan.get("title"))
        d.setdefault("research_stage", plan.get("research_stage"))
        study_row = conn.execute(
            "SELECT title, research_stage, status AS study_status, updated_at FROM studies WHERE research_id=?",
            (research_id,),
        ).fetchone()
        if study_row is not None:
            d["title"] = study_row["title"] or d.get("title")
            d["research_stage"] = study_row["research_stage"] or d.get("research_stage")
            d["study_status"] = study_row["study_status"]
        return d
    finally:
        conn.close()


def list_studies(store: Any, *, status: str | None = None, stage: str | None = None) -> list[dict[str, Any]]:
    conn = connect(store)
    try:
        q = "SELECT * FROM studies"
        clauses, params = [], []
        if status:
            clauses.append("status=?")
            params.append(status.upper())
        if stage:
            clauses.append("research_stage=?")
            params.append(stage.upper())
        if clauses:
            q += " WHERE " + " AND ".join(clauses)
        q += " ORDER BY research_id"
        return [dict(r) for r in conn.execute(q, params).fetchall()]
    finally:
        conn.close()


def set_study_status(store: Any, research_id: str, status: str, version: int | None = None) -> dict[str, Any]:
    if status not in STUDY_STATUSES:
        raise ResearchSpecError(f"invalid status {status!r}")
    conn = connect(store)
    try:
        if version is None:
            row = conn.execute(
                "SELECT version FROM studies WHERE research_id=?", (research_id,)
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT version FROM studies WHERE research_id=?", (research_id,)
            ).fetchone()
        if row is None:
            raise ResearchSpecError(f"study not found: {research_id}", code=ErrorCode.SPEC_NOT_FOUND)
        ver = int(version if version is not None else row["version"])
        now = now_utc()
        conn.execute("UPDATE studies SET status=?, updated_at=? WHERE research_id=?", (status, now, research_id))
        conn.execute(
            "UPDATE plan_versions SET status=?, updated_at=? WHERE research_id=? AND version=?",
            (status, now, research_id, ver),
        )
        conn.commit()
        return {"research_id": research_id, "version": ver, "status": status}
    finally:
        conn.close()


def compare_studies(store: Any, id_a: str, id_b: str) -> dict[str, Any]:
    a = load_study(store, id_a)
    b = load_study(store, id_b)
    pa, pb = a["plan"], b["plan"]
    keys = sorted(set(pa) | set(pb))
    diffs = {}
    for k in keys:
        if k in ("_config_path",):
            continue
        if pa.get(k) != pb.get(k):
            diffs[k] = {"a": pa.get(k), "b": pb.get(k)}
    return {
        "research_a": {"research_id": id_a, "version": a["version"], "plan_hash": a["plan_hash"], "title": a["title"], "status": a["status"]},
        "research_b": {"research_id": id_b, "version": b["version"], "plan_hash": b["plan_hash"], "title": b["title"], "status": b["status"]},
        "different_fields": sorted(diffs),
        "diffs": diffs,
        "same_question": pa.get("research_question") == pb.get("research_question"),
        "same_stage": pa.get("research_stage") == pb.get("research_stage"),
    }
