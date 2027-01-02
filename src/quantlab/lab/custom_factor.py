"""Custom factor SDK, metadata contract and versioned factor asset store.

This module implements the unified *Custom Factor SDK* for Phase 8.4.2.  It
supports two definition paths with one unified metadata/output contract:

* ``EXPRESSION`` - declarative factor using the existing safe expression
  language (``quantlab.engine.expressions``).
* ``PYTHON`` - user/Agent-written Python class ``class Factor(CustomFactor)``
  living inside the isolated research workspace
  (``<artifacts>/research/<research_id>/factors/<factor_id>/factor.py``).
  It is executed only through a reviewed-code execution backend (see
  ``quantlab.lab.research_execution``).

Design constraints (never violated):

* No core source edits are needed to add a Python custom factor.
* Factor definitions are generic; nothing here is factor-specific.
* Registered custom factors are *research assets* under
  ``<artifacts>/research/<research_id>/factors/<factor_id>/versions/<version>/``.
  They never enter the built-in ``FactorRegistry``, the paper-trading strategy
  library or any formal account.
* ``factor_id`` + ``factor_version`` identify an immutable content snapshot;
  registering different content under an existing version is a conflict.

Directory isolation is **not** an OS-level sandbox.  See
``docs/RESEARCH_ISOLATION.md`` and ``docs/CUSTOM_FACTOR_SDK.md``.
"""

from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import yaml

from quantlab.engine.expressions import (
    FIELDS,
    ExpressionError,
    expression_hash,
    normalize_expression,
    parse_expression,
)
from quantlab.timeutil import now_iso

FACTOR_ASSET_SCHEMA = "quantlab.custom_factor.v1"
FACTOR_ID_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")

SOURCE_TYPES = (
    "BUILTIN",
    "EXPRESSION",
    "AGENT_GENERATED",
    "USER_DEFINED",
    "PAPER_REPRODUCTION",
)
DEFINITION_TYPES = ("python", "expression")
LIFECYCLE_STATES = ("DRAFT", "VALIDATING", "VALIDATED", "RESEARCHED", "REJECTED", "ARCHIVED")
SUPPORTED_FREQUENCIES = ("daily",)

DEFAULT_SOURCE_TYPE = "AGENT_GENERATED"
SUPPORTED_FIELDS = tuple(sorted(k for k in FIELDS if k not in ("log_market_cap", "log_float_market_cap")))

# Fields that can actually be materialized from the shared PIT research panel
# by ``ResearchDataProvider`` (subset of the expression language fields whose
# data are available in the warehouse; market_cap/float_market_cap need PIT
# share data that may be absent -> still listed but reported as coverage gap).
DATA_PROVIDER_FIELDS = tuple(sorted(FIELDS))


class FactorAssetError(ValueError):
    """Structured custom-factor error with a stable machine code."""

    def __init__(self, message: str, *, code: str = "E_INVALID_FACTOR", detail: Any = None):
        super().__init__(message)
        self.code = code
        self.detail = detail


# ---------------------------------------------------------------------------
# SDK contract: FactorData / FactorContext / CustomFactor
# ---------------------------------------------------------------------------
@dataclass
class FactorData:
    """Read-only input data slice handed to ``compute(data, context)``.

    Only platform-provided, PIT-aligned fields declared in
    ``required_fields`` are present.  Forward-return labels are **never**
    included; factor computation and label evaluation are separate processes.
    """

    calendar: tuple[str, ...]
    symbols: tuple[str, ...]
    fields: dict[str, np.ndarray]
    eligible: np.ndarray
    window_start_row: int
    parameters: dict[str, Any]
    data_version: str | None = None

    def __post_init__(self) -> None:
        if not isinstance(self.eligible, np.ndarray):
            self.eligible = np.asarray(self.eligible, dtype=bool)

    @property
    def n_days(self) -> int:
        return len(self.calendar)

    @property
    def n_syms(self) -> int:
        return len(self.symbols)

    @property
    def dates(self) -> tuple[str, ...]:
        return self.calendar

    def field(self, name: str) -> np.ndarray:
        """Return the dense ``[n_days, n_syms]`` float64 array for ``name``."""
        if name not in self.fields:
            raise KeyError(
                f"field {name!r} was not requested/available; declared fields: {sorted(self.fields)}"
            )
        return self.fields[name]

    def has_field(self, name: str) -> bool:
        return name in self.fields

    def as_dict(self) -> dict[str, Any]:
        return {
            "calendar": list(self.calendar),
            "symbols": list(self.symbols),
            "fields": sorted(self.fields),
            "n_days": self.n_days,
            "n_syms": self.n_syms,
            "window_start_row": int(self.window_start_row),
            "parameters": dict(self.parameters),
            "data_version": self.data_version,
        }


@dataclass
class FactorContext:
    """Execution context metadata (no market data, no labels)."""

    factor_id: str
    factor_version: str
    research_id: str | None
    frequency: str
    as_of: str | None
    start: str | None
    end: str | None
    lookback: int
    parameters: dict[str, Any]
    data_version: str | None
    warmup_rows: int
    window_start_row: int
    direction: str = "higher_is_better"
    note: str = (
        "Factor computation receives only trailing PIT data up to as_of; forward-return labels "
        "are never provided and evaluation is performed by the platform."
    )

    def __getitem__(self, key: str) -> Any:
        return getattr(self, key)

    def as_dict(self) -> dict[str, Any]:
        return {
            "factor_id": self.factor_id,
            "factor_version": self.factor_version,
            "research_id": self.research_id,
            "frequency": self.frequency,
            "as_of": self.as_of,
            "start": self.start,
            "end": self.end,
            "lookback": int(self.lookback),
            "parameters": dict(self.parameters),
            "data_version": self.data_version,
            "warmup_rows": int(self.warmup_rows),
            "window_start_row": int(self.window_start_row),
            "direction": self.direction,
            "note": self.note,
        }


class CustomFactor:
    """Base class for Python custom factors living in a research workspace.

    Subclasses set the class attributes below and implement
    ``compute(self, data: FactorData, context: FactorContext)`` returning a
    dense ``[n_days, n_syms]`` float array (or a DataFrame with columns
    ``date, symbol, value``).  Non-finite results must be returned as ``NaN``;
    ``+/-Inf`` is rejected by validation.

    Missing values in inputs are ``NaN`` and must be handled by the factor
    (no forward filling of future data is possible; rolling ops must be
    trailing-only).
    """

    factor_id: str = ""
    factor_name: str = ""
    factor_version: str = "1.0.0"
    description: str = ""
    mathematical_definition: str = ""
    required_fields: tuple[str, ...] = ()
    lookback: int = 1
    frequency: str = "daily"
    parameters: dict[str, Any] = {}
    direction: str = "higher_is_better"
    source_type: str = "AGENT_GENERATED"
    source_reference: str = ""
    author_type: str = "agent"

    def validate_metadata(self) -> list[str]:
        """Return a list of metadata validation errors (empty = valid)."""
        return validate_factor_metadata(self.metadata_dict())

    def validate_parameters(self, parameters: dict[str, Any]) -> dict[str, Any]:
        """Override to validate/cast runtime parameters; default passthrough."""
        return dict(parameters)

    def metadata_dict(self) -> dict[str, Any]:
        return {
            "factor_id": self.factor_id,
            "factor_name": self.factor_name,
            "factor_version": self.factor_version,
            "description": self.description,
            "mathematical_definition": self.mathematical_definition,
            "required_fields": list(self.required_fields),
            "lookback": self.lookback,
            "frequency": self.frequency,
            "parameters": dict(self.parameters),
            "direction": self.direction,
            "source_type": self.source_type,
            "source_reference": self.source_reference,
            "author_type": self.author_type,
        }

    def compute(self, data: FactorData, context: FactorContext) -> Any:  # pragma: no cover - interface
        raise NotImplementedError("custom factor must implement compute(data, context)")


# ---------------------------------------------------------------------------
# Metadata validation & hashing
# ---------------------------------------------------------------------------
def builtin_factor_ids() -> set[str]:
    """All built-in / legacy factor ids and aliases (custom ids must not collide)."""
    from quantlab.factors.base import get_default_registry
    from quantlab.factors.registry import FACTOR_ALIASES, FACTOR_SPECS

    ids = set(FACTOR_SPECS) | set(FACTOR_ALIASES)
    try:
        reg = get_default_registry()
        ids |= set(reg._definitions)  # noqa: SLF001 - registry view
        for d in reg.list():
            ids.add(str(d.get("factor_id")))
    except Exception:  # noqa: BLE001
        pass
    return {str(x).lower() for x in ids}


def normalize_metadata(raw: dict[str, Any]) -> dict[str, Any]:
    """Fill defaults and normalize types of a factor metadata mapping."""
    meta = dict(raw or {})
    meta.setdefault("factor_version", "1.0.0")
    meta.setdefault("definition_type", "python")
    meta.setdefault("frequency", "daily")
    meta.setdefault("direction", "higher_is_better")
    meta.setdefault("parameters", {})
    meta.setdefault("required_fields", [])
    meta.setdefault("lookback", 1)
    meta.setdefault("description", "")
    meta.setdefault("mathematical_definition", "")
    meta.setdefault("factor_name", str(meta.get("factor_id") or "").replace("_", " ").title())
    meta.setdefault("source_type", DEFAULT_SOURCE_TYPE)
    meta.setdefault("author_type", "agent")
    meta.setdefault("source_reference", "")
    meta.setdefault("hypothesis", "")
    meta.setdefault("research_id", None)
    meta["factor_id"] = str(meta.get("factor_id") or "").strip()
    meta["factor_version"] = str(meta.get("factor_version") or "1.0.0").strip()
    meta["definition_type"] = str(meta.get("definition_type") or "python").strip().lower()
    meta["frequency"] = str(meta.get("frequency") or "daily").strip().lower()
    meta["source_type"] = str(meta.get("source_type") or DEFAULT_SOURCE_TYPE).strip().upper()
    rf = meta.get("required_fields") or []
    if isinstance(rf, str):
        rf = [x.strip() for x in rf.split(",") if x.strip()]
    meta["required_fields"] = [str(x).strip() for x in rf]
    import contextlib

    with contextlib.suppress(Exception):
        meta["lookback"] = int(meta.get("lookback", 1))
    if not isinstance(meta.get("parameters"), dict):
        meta["parameters"] = {}
    return meta


def validate_factor_metadata(raw: dict[str, Any], *, allow_reserved_source: bool = False) -> list[str]:
    """Static metadata contract validation. Returns a list of error strings."""
    meta = normalize_metadata(raw)
    errors: list[str] = []
    fid = meta["factor_id"]
    if not FACTOR_ID_RE.match(fid):
        errors.append(
            "factor_id must match ^[a-z][a-z0-9_]{2,63}$ (lowercase letters/digits/underscore, 3-64 chars)"
        )
    builtins = builtin_factor_ids()
    if fid.lower() in builtins:
        errors.append(f"factor_id {fid!r} collides with a built-in/legacy registered factor id or alias")
    if meta["definition_type"] not in DEFINITION_TYPES:
        errors.append(f"definition_type must be one of {DEFINITION_TYPES}, got {meta['definition_type']!r}")
    if not meta["factor_name"]:
        errors.append("factor_name is required")
    if not str(meta["factor_version"]).strip():
        errors.append("factor_version is required")
    if not meta["description"]:
        errors.append("description is required")
    if not meta["mathematical_definition"]:
        errors.append("mathematical_definition is required")
    if meta["frequency"] not in SUPPORTED_FREQUENCIES:
        errors.append(
            f"frequency {meta['frequency']!r} is not supported; only {SUPPORTED_FREQUENCIES} is available "
            "(other frequencies are explicitly UNAVAILABLE, never faked)"
        )
    if meta["direction"] not in ("higher_is_better", "lower_is_better", "two_sided"):
        errors.append("direction must be higher_is_better | lower_is_better | two_sided")
    if meta["source_type"] not in SOURCE_TYPES:
        errors.append(f"source_type must be one of {SOURCE_TYPES}")
    if not allow_reserved_source and meta["source_type"] == "BUILTIN":
        errors.append("source_type BUILTIN is reserved for platform built-in factors; use EXPRESSION/USER_DEFINED/AGENT_GENERATED")
    if not isinstance(meta["lookback"], int) or meta["lookback"] < 1:
        errors.append("lookback must be an integer >= 1")
    if meta["definition_type"] == "python" and not meta["required_fields"]:
        errors.append("required_fields must list at least one input field for python factors")
    elif meta["definition_type"] == "expression" and not meta.get("expression"):
        errors.append("expression definition requires metadata.expression")
    for f in meta["required_fields"]:
        if f not in DATA_PROVIDER_FIELDS:
            errors.append(f"unsupported required field {f!r}; available fields: {list(DATA_PROVIDER_FIELDS)}")
    if not isinstance(meta["parameters"], dict):
        errors.append("parameters must be a mapping")
    if not meta["author_type"]:
        errors.append("author_type is required")
    return errors


def canonical_json(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# Cosmetic / descriptive-only fields excluded from ``metadata_hash``:
# ``created_at``, ``updated_at``, ``validation_status``, ``lifecycle_status``,
# ``approved``, ``approval``, ``registered_at``, ``research_id``, ``hypothesis``,
# ``factor_name``, ``description``, ``mathematical_definition`` (prose only).
# Execution/identity-relevant fields INCLUDED: ``factor_id``, ``factor_version``,
# ``definition_type``, ``required_fields``, ``lookback``, ``frequency``,
# ``parameters``, ``expression``, ``direction``, ``source_type``,
# ``source_reference``, ``author_type`` (changing any of these requires a new
# registered version and invalidates approval).
_COSMETIC_METADATA_FIELDS = (
    "factor_name",
    "description",
    "mathematical_definition",
    "hypothesis",
)


# Versioned metadata hash scheme.  Scheme 1 (legacy, versions registered before
# commit f936a83) hashed only identity/fields/params/expression; scheme 2 adds
# direction/source_type/source_reference/author_type.  New version records store
# ``metadata_hash_version: 2``; records without the marker are verified against
# either scheme so previously registered immutable versions keep working after
# upgrade (see docs/CUSTOM_FACTOR_SDK.md "Version/hash compatibility").
METADATA_HASH_VERSION = 2
_METADATA_HASH_FIELDS_V1 = (
    "factor_id",
    "factor_version",
    "definition_type",
    "required_fields",
    "lookback",
    "frequency",
    "parameters",
    "expression",
)
_METADATA_HASH_FIELDS_V2 = _METADATA_HASH_FIELDS_V1 + (
    "direction",
    "source_type",
    "source_reference",
    "author_type",
)


def _metadata_core(meta: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    m = normalize_metadata(meta)
    return {k: m.get(k) for k in fields}


def legacy_metadata_hash(meta: dict[str, Any]) -> str:
    """Scheme-1 metadata hash (direction/source/author excluded) for legacy version records."""
    return sha256_text(canonical_json(_metadata_core(meta, _METADATA_HASH_FIELDS_V1)))


def metadata_hash(meta: dict[str, Any]) -> str:
    """Current (scheme 2) hash of execution/identity-relevant metadata."""
    return sha256_text(canonical_json(_metadata_core(meta, _METADATA_HASH_FIELDS_V2)))


def metadata_hash_matches(meta: dict[str, Any], version_record: dict[str, Any]) -> bool:
    """True if working metadata matches the registered version under its hash scheme.

    Version records carry ``metadata_hash_version`` (2 for new records).  Legacy
    records without the marker (registered before the scheme-2 change) are
    accepted when the recomputed current *or* legacy hash equals the stored hash.
    """
    stored = version_record.get("metadata_hash")
    if not stored:
        return False
    scheme = version_record.get("metadata_hash_version")
    if scheme is None:
        return stored in (metadata_hash(meta), legacy_metadata_hash(meta))
    try:
        scheme_int = int(scheme)
    except (TypeError, ValueError):
        return stored in (metadata_hash(meta), legacy_metadata_hash(meta))
    if scheme_int >= 2:
        return stored == metadata_hash(meta)
    return stored == legacy_metadata_hash(meta)


def effective_content_hash(meta: dict[str, Any], code_hash: str | None) -> str:
    m = normalize_metadata(meta)
    return sha256_text(
        canonical_json(
            {
                "metadata_hash": metadata_hash(m),
                "code_hash": code_hash,
                "definition_type": m["definition_type"],
                "expression": m.get("expression"),
            }
        )
    )


def legacy_effective_content_hash(meta: dict[str, Any], code_hash: str | None) -> str:
    m = normalize_metadata(meta)
    return sha256_text(
        canonical_json(
            {
                "metadata_hash": legacy_metadata_hash(m),
                "code_hash": code_hash,
                "definition_type": m["definition_type"],
                "expression": m.get("expression"),
            }
        )
    )


# ---------------------------------------------------------------------------
# Workspace factor paths & versioned asset store
# ---------------------------------------------------------------------------
def _research_ws(store: Any, research_id: str) -> Path:
    from quantlab.lab.workspace import research_workspace_dir

    return research_workspace_dir(store, research_id)


def factor_dir(store: Any, research_id: str, factor_id: str) -> Path:
    fid = str(factor_id or "").strip()
    if not FACTOR_ID_RE.match(fid):
        raise FactorAssetError(
            f"factor_id must match {FACTOR_ID_RE.pattern}", code="E_INVALID_FACTOR_ID"
        )
    ws = _research_ws(store, research_id)
    base = (ws / "factors").resolve()
    out = (base / fid).resolve()
    if out.parent != base:
        raise FactorAssetError("factor_id escapes the workspace factors directory", code="E_INVALID_FACTOR_ID")
    return out


def factor_working_files(store: Any, research_id: str, factor_id: str) -> dict[str, Path]:
    d = factor_dir(store, research_id, factor_id)
    return {
        "dir": d,
        "metadata": d / "metadata.yaml",
        "python": d / "factor.py",
    }


def factor_tests_dir(store: Any, research_id: str) -> Path:
    ws = _research_ws(store, research_id)
    return ws / "tests"


def factor_test_file(store: Any, research_id: str, factor_id: str) -> Path | None:
    """Locate the workspace test file for a factor (generic or factor-specific)."""
    tdir = factor_tests_dir(store, research_id)
    specific = tdir / f"test_{factor_id}.py"
    if specific.exists():
        return specific
    generic = tdir / "test_factor.py"
    return generic if generic.exists() else None


def factor_reference_file(store: Any, research_id: str, factor_id: str) -> Path | None:
    tdir = factor_tests_dir(store, research_id)
    specific = tdir / f"reference_{factor_id}.py"
    if specific.exists():
        return specific
    generic = tdir / "reference.py"
    return generic if generic.exists() else None


def load_working_metadata(store: Any, research_id: str, factor_id: str) -> dict[str, Any]:
    paths = factor_working_files(store, research_id, factor_id)
    if not paths["metadata"].exists():
        raise FactorAssetError(
            f"factor {factor_id!r} not initialized in research {research_id!r}; "
            f"run `quantlab factor init --research-id {research_id} --factor-id {factor_id} ...`",
            code="E_FACTOR_NOT_FOUND",
        )
    raw = yaml.safe_load(paths["metadata"].read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise FactorAssetError("metadata.yaml must be a mapping", code="E_INVALID_FACTOR_METADATA")
    meta = normalize_metadata(raw)
    meta.setdefault("research_id", research_id)
    if not meta.get("research_id"):
        meta["research_id"] = research_id
    return meta


def versions_dir(store: Any, research_id: str, factor_id: str) -> Path:
    return factor_dir(store, research_id, factor_id) / "versions"


def version_dir(store: Any, research_id: str, factor_id: str, version: str) -> Path:
    ver = str(version or "").strip()
    if not re.match(r"^[0-9A-Za-z][0-9A-Za-z_.+-]{0,39}$", ver):
        raise FactorAssetError(f"invalid factor_version {version!r}", code="E_INVALID_FACTOR_VERSION")
    base = versions_dir(store, research_id, factor_id).resolve()
    out = (base / ver).resolve()
    if out.parent != base:
        raise FactorAssetError("factor_version escapes versions directory", code="E_INVALID_FACTOR_VERSION")
    return out


def _write_json_atomic(path: Path, payload: Any, *, overwrite: bool = True) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() and not overwrite:
        raise FactorAssetError(f"immutable file already exists: {path}", code="E_FACTOR_VERSION_CONFLICT")
    tmp = path.with_suffix(path.suffix + f".{dt.datetime.now().strftime('%H%M%S%f')}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(path)


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def _version_token_key(text: str) -> tuple[tuple[int, int, str], ...]:
    tokens: list[tuple[int, int, str]] = []
    for part in re.findall(r"\d+|[A-Za-z]+", text):
        if part.isdigit():
            tokens.append((0, int(part), ""))
        else:
            tokens.append((1, 0, part.lower()))
    return tuple(tokens)


def parse_version_key(version: Any) -> tuple[Any, ...]:
    """Semantic version sort key.

    Numeric release components sort numerically (``1.10.0 > 1.9.0 > 1.2.0``) and
    a prerelease sorts *before* its final release (``2.0.0-rc1 < 2.0.0``), per
    SemVer precedence.  Build metadata (``+...``) is ignored for ordering; the
    raw string is a final deterministic tie-break.  Non-semver labels fall back
    to token ordering.
    """
    raw = str(version or "").strip()
    core = raw.split("+", 1)[0]
    if "-" in core:
        head, prerelease = core.split("-", 1)
        if re.fullmatch(r"[vV]?\d+(?:\.\d+)*", head):
            release = tuple(int(x) for x in head.lstrip("vV").split("."))
            return (release, 0, _version_token_key(prerelease), raw)
    if re.fullmatch(r"[vV]?\d+(?:\.\d+)*", core):
        release = tuple(int(x) for x in core.lstrip("vV").split("."))
        return (release, 1, (), raw)
    return ((), 1, _version_token_key(raw), raw)


def list_versions(store: Any, research_id: str, factor_id: str) -> list[dict[str, Any]]:
    """Registered versions sorted ascending by parsed version tuple (registered_at tiebreak).

    ``resolve_version(..., version=None)`` returns the last record, i.e. the
    numerically highest version (e.g. ``1.10.0`` over ``1.9.0``), never a
    lexicographic directory-name mis-ordering.
    """
    vd = versions_dir(store, research_id, factor_id)
    if not vd.exists():
        return []
    out: list[dict[str, Any]] = []
    for p in sorted(vd.iterdir()):
        mp = p / "metadata.json"
        if p.is_dir() and mp.exists():
            try:
                rec = _read_json(mp)
                if isinstance(rec, dict):
                    out.append(rec)
            except Exception:  # noqa: BLE001
                continue
    out.sort(key=lambda r: (parse_version_key(r.get("factor_version")), str(r.get("registered_at") or "")))
    return out


def resolve_version(
    store: Any, research_id: str, factor_id: str, version: str | None = None
) -> dict[str, Any]:
    """Return the registered version record (latest if version is None)."""
    records = list_versions(store, research_id, factor_id)
    if not records:
        raise FactorAssetError(
            f"factor {factor_id!r} has no registered versions in {research_id!r}; "
            f"run `quantlab factor register --research-id {research_id} --factor-id {factor_id}`",
            code="E_FACTOR_NOT_REGISTERED",
        )
    if version:
        for rec in records:
            if rec.get("factor_version") == str(version):
                return rec
        raise FactorAssetError(
            f"factor {factor_id!r} version {version!r} not found; versions: {[r['factor_version'] for r in records]}",
            code="E_FACTOR_VERSION_NOT_FOUND",
        )
    return records[-1]


def working_matches_version(
    store: Any, research_id: str, factor_id: str, version_record: dict[str, Any]
) -> tuple[bool, str | None]:
    """Check that working files equal the registered version snapshot."""
    paths = factor_working_files(store, research_id, factor_id)
    try:
        meta = load_working_metadata(store, research_id, factor_id)
    except Exception as exc:  # noqa: BLE001
        return False, f"cannot read working metadata: {exc}"
    if meta.get("definition_type") == "python":
        if not paths["python"].exists():
            return False, "working factor.py is missing"
        code_hash = sha256_bytes(paths["python"].read_bytes())
        if code_hash != version_record.get("code_hash"):
            return False, "working factor.py differs from registered version (register a new version)"
        if not metadata_hash_matches(meta, version_record):
            return False, "working metadata.yaml differs from registered version (register a new version)"
    else:
        if not metadata_hash_matches(meta, version_record):
            return False, "working metadata.yaml differs from registered version (register a new version)"
    return True, None


def append_lifecycle(
    store: Any,
    research_id: str,
    factor_id: str,
    version: str,
    status: str,
    *,
    reason: str | None = None,
    actor: str = "quantlab",
    at: str | None = None,
    force: bool = False,
) -> dict[str, Any]:
    if status not in LIFECYCLE_STATES:
        raise FactorAssetError(f"invalid lifecycle status {status!r}; allowed: {LIFECYCLE_STATES}")
    vd = version_dir(store, research_id, factor_id, version)
    if not vd.exists():
        raise FactorAssetError(f"version directory not found: {vd}", code="E_FACTOR_VERSION_NOT_FOUND")
    path = vd / "lifecycle.json"
    events = _read_json(path) if path.exists() else []
    if not isinstance(events, list):
        events = []
    last = events[-1]["status"] if events else None
    if last == status and not force:
        return {"status": status, "events": events, "changed": False}
    events.append({"status": status, "at": at or now_iso(), "reason": reason, "actor": actor})
    _write_json_atomic(path, events)
    rec_path = vd / "metadata.json"
    rec = _read_json(rec_path)
    rec["lifecycle_status"] = status
    rec["updated_at"] = now_iso()
    _write_json_atomic(rec_path, rec)
    return {"status": status, "events": events, "changed": True}


def lifecycle_events(store: Any, research_id: str, factor_id: str, version: str) -> list[dict[str, Any]]:
    p = version_dir(store, research_id, factor_id, version) / "lifecycle.json"
    if not p.exists():
        return []
    try:
        data = _read_json(p)
        return data if isinstance(data, list) else []
    except Exception:  # noqa: BLE001
        return []


def register_factor(store: Any, research_id: str, factor_id: str, *, version: str | None = None) -> dict[str, Any]:
    """Snapshot current working factor files as an immutable registered version."""
    paths = factor_working_files(store, research_id, factor_id)
    meta = load_working_metadata(store, research_id, factor_id)
    version_override = str(version).strip() if version else None
    if version_override:
        meta["factor_version"] = version_override
    if meta.get("factor_id") != factor_id:
        raise FactorAssetError(
            f"metadata factor_id {meta.get('factor_id')!r} does not match requested {factor_id!r}",
            code="E_INVALID_FACTOR_METADATA",
        )
    meta["research_id"] = research_id
    errors = validate_factor_metadata(meta)
    if errors:
        raise FactorAssetError(
            "invalid factor metadata: " + "; ".join(errors),
            code="E_INVALID_FACTOR_METADATA",
            detail={"errors": errors},
        )
    def_type = meta["definition_type"]
    code_bytes: bytes | None = None
    expression_ast: dict[str, Any] | None = None
    code_hash: str | None = None
    if def_type == "python":
        if not paths["python"].exists():
            raise FactorAssetError(
                f"python factor file missing: {paths['python']}", code="E_INVALID_FACTOR_METADATA"
            )
        code_bytes = paths["python"].read_bytes()
        code_hash = sha256_bytes(code_bytes)
        # Syntax check only (static; NOT a sandbox)
        try:
            import ast as _ast

            _ast.parse(code_bytes.decode("utf-8"))
        except SyntaxError as exc:
            raise FactorAssetError(
                f"factor.py has a syntax error: {exc}", code="E_FACTOR_SYNTAX_ERROR"
            ) from exc
    else:
        expr_text = str(meta.get("expression") or "").strip()
        try:
            expression_ast = normalize_expression(parse_expression(expr_text))
        except ExpressionError as exc:
            raise FactorAssetError(f"invalid expression: {exc}", code="E_INVALID_EXPRESSION") from exc
        code_hash = expression_hash(expression_ast)
    mhash = metadata_hash(meta)
    chash = effective_content_hash(meta, code_hash)
    legacy_chash = legacy_effective_content_hash(meta, code_hash)
    ver = str(meta["factor_version"])
    vdir = version_dir(store, research_id, factor_id, ver)
    existing = vdir / "metadata.json"
    if existing.exists():
        rec = _read_json(existing)
        same_content = rec.get("content_hash") == chash
        if not same_content and rec.get("metadata_hash_version") is None:
            # Pre-scheme-2 records (or records written without a marker) from before the
            # direction/source/author hash fields were added: an unchanged workspace whose
            # legacy content hash matches is still the same immutable version.
            same_content = rec.get("content_hash") == legacy_chash
        if same_content:
            if version_override:
                _write_working_metadata_version(store, research_id, factor_id, paths, meta["factor_version"])
            return {"created": False, "record": rec}
        raise FactorAssetError(
            f"factor {factor_id!r} version {ver!r} already exists with different content "
            f"(existing content_hash={rec.get('content_hash')}, new={chash}); bump factor_version "
            "in metadata.yaml and register a new version instead of overwriting",
            code="E_FACTOR_VERSION_CONFLICT",
            detail={"existing": rec.get("content_hash"), "new": chash},
        )
    vdir.mkdir(parents=True, exist_ok=True)
    if code_bytes is not None:
        (vdir / "factor.py").write_bytes(code_bytes)
        (vdir / "factor.py").chmod(0o444)
    else:
        _write_json_atomic(vdir / "expression.json", {"expression": meta.get("expression"), "ast": expression_ast})
    tf = factor_test_file(store, research_id, factor_id)
    if tf is not None:
        (vdir / "tests").mkdir(exist_ok=True)
        (vdir / "tests" / tf.name).write_bytes(tf.read_bytes())
    rf = factor_reference_file(store, research_id, factor_id)
    if rf is not None:
        (vdir / "tests").mkdir(exist_ok=True)
        (vdir / "tests" / rf.name).write_bytes(rf.read_bytes())
    rec = {
        "schema": FACTOR_ASSET_SCHEMA,
        "factor_id": factor_id,
        "factor_name": meta["factor_name"],
        "factor_version": ver,
        "description": meta["description"],
        "mathematical_definition": meta["mathematical_definition"],
        "required_fields": list(meta["required_fields"]),
        "lookback": int(meta["lookback"]),
        "frequency": meta["frequency"],
        "parameters": dict(meta["parameters"]),
        "author_type": meta["author_type"],
        "source_type": meta["source_type"],
        "source_reference": meta.get("source_reference") or "",
        "definition_type": def_type,
        "expression": meta.get("expression") if def_type == "expression" else None,
        "direction": meta["direction"],
        "hypothesis": meta.get("hypothesis") or "",
        "research_id": research_id,
        "code_hash": code_hash,
        "python_code_hash": code_hash if def_type == "python" else None,
        "metadata_hash": mhash,
        "metadata_hash_version": METADATA_HASH_VERSION,
        "content_hash": chash,
        "content_hash_version": METADATA_HASH_VERSION,
        "dependency_version": {
            "package_version": _package_version(),
            "expression_version": "1",
            "data_provider": "quantlab.lab.research_data.v1",
        },
        "lifecycle_status": "DRAFT",
        "validation_status": "NOT_VALIDATED",
        "created_at": now_iso(),
        "registered_at": now_iso(),
        "updated_at": now_iso(),
        "registry_scope": "RESEARCH_CUSTOM_FACTOR_ASSET (never builtin FactorRegistry / paper trading)",
    }
    # lifecycle event first (immutable files get written before metadata.json becomes visible).
    # No validation.json placeholder is written: it is created by the FIRST executed
    # validation and is immutable from then on (legacy null placeholders are upgraded once).
    _write_json_atomic(vdir / "lifecycle.json", [{"status": "DRAFT", "at": rec["created_at"], "reason": "registered", "actor": "quantlab"}])
    _write_json_atomic(vdir / "metadata.json", rec)
    if version_override:
        # keep working metadata.yaml version in sync so working files match the registered snapshot
        _write_working_metadata_version(store, research_id, factor_id, paths, meta["factor_version"])
    return {"created": True, "record": rec}


def _write_working_metadata_version(
    store: Any, research_id: str, factor_id: str, paths: dict[str, Path], version: str
) -> None:
    try:
        raw = yaml.safe_load(paths["metadata"].read_text(encoding="utf-8")) or {}
        if isinstance(raw, dict) and raw.get("factor_version") != version:
            raw["factor_version"] = version
            paths["metadata"].write_text(
                yaml.safe_dump(raw, sort_keys=False, allow_unicode=True), encoding="utf-8"
            )
    except Exception:  # noqa: BLE001
        pass


def _package_version() -> str:
    try:
        from quantlab import __version__

        return str(__version__)
    except Exception:  # noqa: BLE001
        return "unknown"


def write_version_file(store: Any, research_id: str, factor_id: str, version: str, name: str, payload: Any) -> Path:
    """Write a non-immutable artifact (validation/reproduction) inside the version dir."""
    if "/" in name or "\\" in name or name.startswith("."):
        raise FactorAssetError("invalid version artifact name")
    vd = version_dir(store, research_id, factor_id, version)
    if not vd.exists():
        raise FactorAssetError(f"version directory not found: {vd}", code="E_FACTOR_VERSION_NOT_FOUND")
    p = vd / name
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    tmp.replace(p)
    return p


def read_version_file(store: Any, research_id: str, factor_id: str, version: str, name: str) -> Any:
    p = version_dir(store, research_id, factor_id, version) / name
    if not p.exists():
        return None
    try:
        return _read_json(p)
    except Exception:  # noqa: BLE001
        return None


# ---------------------------------------------------------------------------
# Auxiliary file snapshot binding (workspace tests/reference <-> registered version)
# ---------------------------------------------------------------------------
def workspace_auxiliary_files(store: Any, research_id: str, factor_id: str) -> dict[str, Path]:
    """Workspace auxiliary code files belonging to this factor, keyed as ``tests/<name>``."""
    out: dict[str, Path] = {}
    t = factor_test_file(store, research_id, factor_id)
    if t is not None:
        out[f"tests/{t.name}"] = t
    r = factor_reference_file(store, research_id, factor_id)
    if r is not None:
        out[f"tests/{r.name}"] = r
    return out


def version_auxiliary_files(store: Any, research_id: str, factor_id: str, version: str) -> dict[str, Path]:
    """Auxiliary files snapshotted in ``versions/<version>/tests/`` during registration."""
    td = version_dir(store, research_id, factor_id, version) / "tests"
    out: dict[str, Path] = {}
    if td.is_dir():
        for p in sorted(td.iterdir()):
            if p.is_file():
                out[f"tests/{p.name}"] = p
    return out


def auxiliary_snapshot_mismatches(store: Any, research_id: str, factor_id: str, version: str) -> list[dict[str, Any]]:
    """Blocking differences between workspace tests/reference files and the version snapshot.

    Workspace auxiliary files are bound to the version snapshot at approval and
    execution: a *present* workspace file whose content differs from the
    snapshot, or an extra workspace auxiliary file not present in the snapshot,
    is a mismatch (``E_FACTOR_CONTENT_MISMATCH``; restore or register a new
    version).  The optional ``tests/reference.py`` / ``tests/test_factor.py``
    files being absent from the workspace are NOT mismatches (the validation
    WARN explicitly allows deleting the unimplemented reference stub, and
    `factor test` simply skips absent optional workspace tests); snapshot-only
    files are reported separately by ``auxiliary_snapshot_missing_optional``.
    """
    ws = workspace_auxiliary_files(store, research_id, factor_id)
    snap = version_auxiliary_files(store, research_id, factor_id, version)
    out: list[dict[str, Any]] = []
    for rel in sorted(set(ws) & set(snap)):
        w, sp = ws[rel], snap[rel]
        wh, sh = sha256_bytes(w.read_bytes()), sha256_bytes(sp.read_bytes())
        if wh != sh:
            out.append({
                "file": rel, "reason": "content_differs_from_registered_version_snapshot",
                "workspace_sha256": wh, "snapshot_sha256": sh,
            })
    for rel in sorted(set(ws) - set(snap)):
        w = ws[rel]
        out.append({
            "file": rel, "reason": "not_in_registered_version_snapshot",
            "workspace_sha256": sha256_bytes(w.read_bytes()),
            "snapshot_sha256": None,
        })
    return out


def auxiliary_snapshot_missing_optional(
    store: Any, research_id: str, factor_id: str, version: str
) -> list[dict[str, Any]]:
    """Snapshot auxiliary files absent from the workspace (optional, not a mismatch)."""
    ws = workspace_auxiliary_files(store, research_id, factor_id)
    snap = version_auxiliary_files(store, research_id, factor_id, version)
    out: list[dict[str, Any]] = []
    for rel in sorted(set(snap) - set(ws)):
        out.append({
            "file": rel,
            "reason": "absent_in_workspace_optional",
            "snapshot_sha256": sha256_bytes(snap[rel].read_bytes()),
        })
    return out


def auxiliary_snapshot_mismatch_message(mismatches: list[dict[str, Any]], version: str) -> str:
    """Human/agent-readable guidance for blocking workspace auxiliary mismatches."""
    changed = [m["file"] for m in mismatches if m.get("reason") == "content_differs_from_registered_version_snapshot"]
    extra = [m["file"] for m in mismatches if m.get("reason") == "not_in_registered_version_snapshot"]
    parts: list[str] = []
    if changed:
        parts.append(
            f"changed vs registered version snapshot: {changed} "
            f"(restore with `factor restore --version {version}` or register the changed tests/reference as a new version)"
        )
    if extra:
        parts.append(
            f"not in registered version snapshot: {extra} "
            "(remove the extra workspace tests/reference file or register it as a new version)"
        )
    other = [m["file"] for m in mismatches if m.get("reason") not in (
        "content_differs_from_registered_version_snapshot", "not_in_registered_version_snapshot"
    )]
    if other:
        parts.append(f"differ from registered version snapshot: {other}")
    return "auxiliary file(s) " + "; ".join(parts) if parts else "auxiliary files differ from registered version snapshot"


# ---------------------------------------------------------------------------
# Immutable validation evidence (append-only records; validation.json never overwritten)
# ---------------------------------------------------------------------------
def validation_records_dir(store: Any, research_id: str, factor_id: str, version: str) -> Path:
    return version_dir(store, research_id, factor_id, version) / "validation_records"


def write_validation_record(
    store: Any, research_id: str, factor_id: str, version: str, payload: dict[str, Any]
) -> dict[str, Any]:
    """Append an immutable execution validation record.

    Writes ``validation_records/<validated_at stamp>_<sha12>.json`` (content-addressed;
    never overwrites an existing file) and writes ``validation.json`` as the legacy
    copy of the FIRST executed validation record.  A missing ``validation.json`` or a
    legacy ``null`` placeholder (written by pre-fix registration for Python factors)
    is replaced exactly once; any existing non-null ``validation.json`` (including one
    pinned by completed study specs) is NEVER overwritten.  Re-running validation
    therefore never changes bytes pinned by completed study specs.
    """
    body = (json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n").encode("utf-8")
    sha = hashlib.sha256(body).hexdigest()
    vd = version_dir(store, research_id, factor_id, version)
    if not vd.exists():
        raise FactorAssetError(f"version directory not found: {vd}", code="E_FACTOR_VERSION_NOT_FOUND")
    rdir = validation_records_dir(store, research_id, factor_id, version)
    rdir.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    base = f"val_{stamp}_{sha[:12]}"
    p = rdir / f"{base}.json"
    n = 0
    while p.exists():
        existing = p.read_bytes()
        if existing == body:
            break
        n += 1
        p = rdir / f"{base}_{n}.json"
    if not p.exists():
        tmp = p.with_suffix(p.suffix + f".{os.getpid()}.tmp")
        tmp.write_bytes(body)
        tmp.replace(p)
    record_rel = f"validation_records/{p.name}"
    legacy_path = vd / "validation.json"
    legacy_written = False
    legacy_replaceable = not legacy_path.exists()
    if not legacy_replaceable:
        # Upgrade a legacy null placeholder exactly once; any non-null existing record
        # (or unreadable/corrupt file) is left untouched and treated as immutable.
        try:
            existing_legacy = _read_json(legacy_path)
        except Exception:  # noqa: BLE001
            existing_legacy = {"_unreadable": True}
        legacy_replaceable = existing_legacy is None
    if legacy_replaceable:
        tmp = legacy_path.with_suffix(".json.tmp")
        tmp.write_bytes(body)
        tmp.replace(legacy_path)
        legacy_written = True
    return {
        "record_path": str(p),
        "record_rel_path": record_rel,
        "record_sha256": sha,
        "legacy_path": str(legacy_path) if legacy_path.exists() else None,
        "legacy_sha256": sha256_bytes(legacy_path.read_bytes()) if legacy_path.exists() else None,
        "legacy_written": legacy_written,
    }


def latest_validation_record(store: Any, research_id: str, factor_id: str, version: str) -> dict[str, Any] | None:
    """Return the latest executed validation record (payload, path, sha256)."""
    vd = version_dir(store, research_id, factor_id, version)
    mp = vd / "metadata.json"
    meta: dict[str, Any] = {}
    if mp.exists():
        try:
            meta = _read_json(mp) or {}
        except Exception:  # noqa: BLE001
            meta = {}
    rel = meta.get("latest_validation_record")
    cand: Path | None = None
    if rel:
        cand = (vd / str(rel)).resolve()
        try:
            cand.relative_to(vd.resolve())
        except ValueError:
            cand = None
    if cand is None or not cand.is_file():
        legacy = vd / "validation.json"
        cand = legacy if legacy.is_file() else None
    if cand is None:
        return None
    try:
        payload = _read_json(cand)
    except Exception:  # noqa: BLE001
        return None
    if not isinstance(payload, dict):
        return None
    return {
        "payload": payload,
        "path": str(cand),
        "sha256": sha256_bytes(cand.read_bytes()),
        "from_latest_pointer": bool(rel and cand.name != "validation.json"),
    }


def update_validation_state(
    store: Any,
    research_id: str,
    factor_id: str,
    version: str,
    *,
    record_rel_path: str,
    record_sha256: str,
    status: str,
    passed: bool,
    validated_at: str,
    start: str | None,
    end: str | None,
) -> None:
    """Update metadata latest-validation pointer + append-only history (never erases history)."""
    vd = version_dir(store, research_id, factor_id, version)
    mp = vd / "metadata.json"
    if not mp.exists():
        return
    try:
        rec = _read_json(mp)
    except Exception:  # noqa: BLE001
        return
    history = rec.get("validation_history")
    if not isinstance(history, list):
        history = []
    entry = {
        "record": record_rel_path,
        "sha256": record_sha256,
        "status": status,
        "passed": bool(passed),
        "validated_at": validated_at,
        "start": start,
        "end": end,
    }
    legacy_path = vd / "validation.json"
    if legacy_path.exists() and "legacy_validation_sha256" not in rec:
        rec["legacy_validation_sha256"] = sha256_bytes(legacy_path.read_bytes())
    history.append(entry)
    rec["validation_status"] = status
    rec["validation_passed"] = bool(passed)
    rec["latest_validation_record"] = record_rel_path
    rec["latest_validation_sha256"] = record_sha256
    rec["latest_validated_at"] = validated_at
    rec["validation_period"] = {"start": start, "end": end}
    rec["validation_history"] = history
    rec["updated_at"] = now_iso()
    _write_json_atomic(mp, rec)


def diff_versions(
    store: Any, research_id: str, factor_id: str, from_version: str, to_version: str
) -> dict[str, Any]:
    """Structured code + metadata diff between two registered versions."""
    a = resolve_version(store, research_id, factor_id, from_version)
    b = resolve_version(store, research_id, factor_id, to_version)
    ad = version_dir(store, research_id, factor_id, from_version)
    bd = version_dir(store, research_id, factor_id, to_version)

    def _text(p: Path) -> str:
        return p.read_text(encoding="utf-8") if p.exists() else ""

    code_a = _text(ad / "factor.py")
    code_b = _text(bd / "factor.py")
    code_diff = "\n".join(
        difflib.unified_diff(
            code_a.splitlines(), code_b.splitlines(),
            fromfile=f"{factor_id}@{from_version}/factor.py",
            tofile=f"{factor_id}@{to_version}/factor.py",
            lineterm="",
        )
    )
    meta_fields = (
        "factor_name", "description", "mathematical_definition", "required_fields",
        "lookback", "frequency", "parameters", "direction", "expression", "source_type",
    )
    field_diffs = {
        k: {"from": a.get(k), "to": b.get(k)}
        for k in meta_fields
        if a.get(k) != b.get(k)
    }
    return {
        "factor_id": factor_id,
        "from_version": from_version,
        "to_version": to_version,
        "from_content_hash": a.get("content_hash"),
        "to_content_hash": b.get("content_hash"),
        "code_changed": code_a != code_b,
        "metadata_field_diffs": field_diffs,
        "code_diff": code_diff,
        "code_diff_lines": len(code_diff.splitlines()) if code_diff else 0,
    }


def restore_version(store: Any, research_id: str, factor_id: str, version: str) -> dict[str, Any]:
    """Restore working files from a registered version (never touches versions/runs/experiments)."""
    rec = resolve_version(store, research_id, factor_id, version)
    vd = version_dir(store, research_id, factor_id, version)
    paths = factor_working_files(store, research_id, factor_id)
    paths["dir"].mkdir(parents=True, exist_ok=True)
    restored = []
    if rec.get("definition_type") == "python":
        src = vd / "factor.py"
        if not src.exists():
            raise FactorAssetError("version snapshot factor.py missing", code="E_ARTIFACT_MISSING")
        paths["python"].write_bytes(src.read_bytes())
        restored.append("factor.py")
    meta = {k: rec[k] for k in (
        "factor_id", "factor_name", "factor_version", "description", "mathematical_definition",
        "required_fields", "lookback", "frequency", "parameters", "author_type", "source_type",
        "source_reference", "definition_type", "direction", "hypothesis",
    ) if k in rec}
    if rec.get("definition_type") == "expression":
        meta["expression"] = rec.get("expression")
    paths["metadata"].write_text(yaml.safe_dump(meta, sort_keys=False, allow_unicode=True), encoding="utf-8")
    restored.append("metadata.yaml")
    # restore snapshotted workspace auxiliary files (tests/test_factor.py, tests/reference.py)
    # into the workspace tests/ directory (workspace only; versions/runs/experiments untouched).
    snap_tests = vd / "tests"
    if snap_tests.is_dir():
        tdir = factor_tests_dir(store, research_id)
        tdir.mkdir(parents=True, exist_ok=True)
        for sp in sorted(snap_tests.iterdir()):
            if sp.is_file():
                (tdir / sp.name).write_bytes(sp.read_bytes())
                restored.append(f"tests/{sp.name}")
    return {
        "factor_id": factor_id,
        "restored_version": version,
        "restored_files": restored,
        "workspace_tests_restored": [f for f in restored if f.startswith("tests/")],
        "content_hash": rec.get("content_hash"),
    }


# ---------------------------------------------------------------------------
# Workspace factor asset queries
# ---------------------------------------------------------------------------
def _all_workspace_factor_records(store: Any) -> list[dict[str, Any]]:
    root = (Path(store.settings.artifacts_dir) / "research").resolve()
    out: list[dict[str, Any]] = []
    if not root.exists():
        return out
    for ws in sorted(root.iterdir()):
        if not ws.is_dir() or ws.name in ("phase4", "phase4_1", "phase3", "phase3_5", "phase5", "phase6", "papers"):
            continue
        fdir = ws / "factors"
        if not fdir.is_dir():
            continue
        for fd in sorted(fdir.iterdir()):
            if not fd.is_dir():
                continue
            vd = fd / "versions"
            if not vd.is_dir():
                continue
            for ver in sorted(vd.iterdir()):
                mp = ver / "metadata.json"
                if mp.is_file():
                    try:
                        rec = _read_json(mp)
                        if isinstance(rec, dict):
                            out.append(rec)
                    except Exception:  # noqa: BLE001
                        continue
    return out


def find_factor_assets(
    store: Any, factor_id: str | None = None, research_id: str | None = None
) -> list[dict[str, Any]]:
    recs = _all_workspace_factor_records(store)
    if research_id:
        recs = [r for r in recs if r.get("research_id") == research_id]
    if factor_id:
        recs = [r for r in recs if r.get("factor_id") == factor_id]
    return recs


def _factor_experiments(store: Any, research_id: str, factor_id: str) -> list[dict[str, Any]]:
    """Experiment records in the workspace (and linked backtest workspaces) referencing factor_id."""
    root = (Path(store.settings.artifacts_dir) / "research").resolve()
    candidates: list[tuple[Path, bool]] = []
    own = _research_ws(store, research_id) / "experiments"
    if own.is_dir():
        candidates.append((own, True))
    if root.is_dir():
        for ws in sorted(root.iterdir()):
            if not ws.is_dir() or ws.name in ("phase4", "phase4_1", "phase3", "phase3_5", "phase5", "phase6", "papers"):
                continue
            if ws.name == research_id:
                continue
            ed = ws / "experiments"
            if ed.is_dir():
                candidates.append((ed, False))
    out: list[dict[str, Any]] = []
    for exp_dir, is_own in candidates:
        for p in sorted(exp_dir.glob("*.json")):
            try:
                rec = _read_json(p)
            except Exception:  # noqa: BLE001
                continue
            if not isinstance(rec, dict):
                continue
            fd = rec.get("factor_definition")
            if not (rec.get("factor_id") == factor_id or (isinstance(fd, dict) and fd.get("factor_id") == factor_id)):
                continue
            if not is_own and rec.get("factor_research_id") != research_id:
                continue
            out.append(rec)
    return out


def inspect_factor(
    store: Any,
    research_id: str,
    factor_id: str,
    *,
    version: str | None = None,
    correlate: bool = False,
) -> dict[str, Any]:
    """Asset query: definition/code versions/formula/experiments/metrics/validation/reproduction."""
    recs = [r for r in list_versions(store, research_id, factor_id)]
    if not recs:
        raise FactorAssetError(
            f"factor {factor_id!r} has no registered versions in {research_id!r}",
            code="E_FACTOR_NOT_REGISTERED",
        )
    rec = resolve_version(store, research_id, factor_id, version)
    ver = rec["factor_version"]
    latest_val = latest_validation_record(store, research_id, factor_id, ver)
    validation = latest_val["payload"] if latest_val else None
    reproductions = read_version_file(store, research_id, factor_id, ver, "reproductions.json") or []
    runs = read_version_file(store, research_id, factor_id, ver, "runs.json") or []
    events = lifecycle_events(store, research_id, factor_id, ver)
    experiments = _factor_experiments(store, research_id, factor_id)
    factor_exps = [e for e in experiments if (e.get("factor_version") in (None, ver))]
    latest_run = runs[-1] if runs else None
    metrics = (latest_run or {}).get("metrics") if isinstance(latest_run, dict) else None
    if metrics is None and factor_exps:
        metrics = (factor_exps[-1] or {}).get("metrics")
    correlated = None
    if isinstance(validation, dict):
        for chk in validation.get("checks") or []:
            if chk.get("check_id") == "duplicate_factor":
                correlated = (chk.get("evidence") or {}).get("correlations")
    working_matches, working_reason = working_matches_version(store, research_id, factor_id, rec)
    aux_mismatches = auxiliary_snapshot_mismatches(store, research_id, factor_id, ver)
    aux_missing_optional = auxiliary_snapshot_missing_optional(store, research_id, factor_id, ver)
    effective_working_match = bool(working_matches and not aux_mismatches)
    effective_working_reason = working_reason
    if working_matches and aux_mismatches:
        effective_working_reason = auxiliary_snapshot_mismatch_message(aux_mismatches, ver)
    return {
        "factor_id": factor_id,
        "research_id": research_id,
        "version": rec,
        "versions": [
            {
                "factor_version": r.get("factor_version"),
                "content_hash": r.get("content_hash"),
                "code_hash": r.get("code_hash"),
                "metadata_hash": r.get("metadata_hash"),
                "lifecycle_status": r.get("lifecycle_status"),
                "validation_status": r.get("validation_status"),
                "created_at": r.get("created_at"),
            }
            for r in recs
        ],
        "lifecycle": events,
        "validation": {
            "status": rec.get("validation_status"),
            "passed": None if not isinstance(validation, dict) else validation.get("passed"),
            "summary": None if not isinstance(validation, dict) else validation.get("summary"),
            "artifact": latest_val["path"] if latest_val else None,
            "artifact_sha256": latest_val["sha256"] if latest_val else None,
            "latest_record": rec.get("latest_validation_record"),
            "validation_period": rec.get("validation_period"),
            "history": rec.get("validation_history") or [],
            "validation_json": str(version_dir(store, research_id, factor_id, ver) / "validation.json")
            if (version_dir(store, research_id, factor_id, ver) / "validation.json").exists() else None,
        },
        "reproduction": {
            "latest": reproductions[-1] if reproductions else None,
            "artifact": str(version_dir(store, research_id, factor_id, ver) / "reproductions.json") if reproductions else None,
        },
        "runs": runs,
        "latest_metrics": metrics,
        "experiments": [
            {
                "experiment_id": e.get("experiment_id"),
                "experiment_name": e.get("experiment_name"),
                "status": e.get("status"),
                "factor_version": e.get("factor_version"),
                "factor_code_hash": e.get("factor_code_hash"),
                "metrics": e.get("metrics"),
                "created_at": e.get("created_at"),
            }
            for e in factor_exps
        ],
        "correlated_factors": correlated,
        "generation_source": {
            "source_type": rec.get("source_type"),
            "source_reference": rec.get("source_reference"),
            "author_type": rec.get("author_type"),
            "research_id": rec.get("research_id"),
            "hypothesis": rec.get("hypothesis"),
        },
        "working_files_match_registered_version": effective_working_match,
        "working_files_mismatch_reason": effective_working_reason,
        "working_code_metadata_match_registered_version": working_matches,
        "auxiliary_snapshot_matches_registered_version": not aux_mismatches,
        "auxiliary_snapshot_mismatches": aux_mismatches,
        "auxiliary_snapshot_missing_optional_files": aux_missing_optional,
        "metadata_hash_version": rec.get("metadata_hash_version"),
        "formal_strategy_library_promotion": "NOT_IMPLEMENTED_FORBIDDEN (custom factors never auto-enter paper trading)",
    }


def record_version_run(
    store: Any, research_id: str, factor_id: str, version: str, entry: dict[str, Any]
) -> Path:
    p = version_dir(store, research_id, factor_id, version) / "runs.json"
    runs = _read_json(p) if p.exists() else []
    if not isinstance(runs, list):
        runs = []
    runs.append(entry)
    return write_version_file(store, research_id, factor_id, version, "runs.json", runs)


__all__ = [
    "CustomFactor",
    "DATA_PROVIDER_FIELDS",
    "DEFAULT_SOURCE_TYPE",
    "DEFINITION_TYPES",
    "FACTOR_ASSET_SCHEMA",
    "FACTOR_ID_RE",
    "FactorAssetError",
    "FactorContext",
    "FactorData",
    "LIFECYCLE_STATES",
    "SOURCE_TYPES",
    "SUPPORTED_FIELDS",
    "SUPPORTED_FREQUENCIES",
    "METADATA_HASH_VERSION",
    "append_lifecycle",
    "auxiliary_snapshot_mismatch_message",
    "auxiliary_snapshot_mismatches",
    "auxiliary_snapshot_missing_optional",
    "builtin_factor_ids",
    "canonical_json",
    "diff_versions",
    "effective_content_hash",
    "legacy_effective_content_hash",
    "legacy_metadata_hash",
    "metadata_hash_matches",
    "factor_dir",
    "factor_reference_file",
    "factor_test_file",
    "factor_working_files",
    "find_factor_assets",
    "inspect_factor",
    "latest_validation_record",
    "lifecycle_events",
    "list_versions",
    "load_working_metadata",
    "metadata_hash",
    "parse_version_key",
    "normalize_metadata",
    "record_version_run",
    "register_factor",
    "resolve_version",
    "restore_version",
    "sha256_bytes",
    "sha256_text",
    "validate_factor_metadata",
    "update_validation_state",
    "validation_records_dir",
    "version_auxiliary_files",
    "version_dir",
    "versions_dir",
    "workspace_auxiliary_files",
    "working_matches_version",
    "write_validation_record",
    "write_version_file",
]
