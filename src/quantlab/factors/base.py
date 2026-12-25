"""Factor definitions, window configuration and the FactorRegistry.

Phase 3 introduces a metadata-rich factor definition (``FactorDefinition``)
while keeping the Phase 2 ``FactorSpec`` registry fully backward compatible.
Each definition carries its mathematical formula, hypothesis, inputs,
parameters, lookback, minimum observations, direction, version and an
``implementation_hash`` that changes whenever the formula, version, handler or
parameters change.  Factor computation is decoupled from evaluation: a
definition only describes *what* to compute; ``factors.compute`` executes it and
``research.*`` evaluates it.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

import yaml

from quantlab.errors import QuantlabError

VALID_WINDOW_MODES = ("valid_observations", "trading_days")
VALID_DIRECTIONS = ("higher_is_better", "lower_is_better")
VALID_MISSING_POLICIES = ("drop", "carry")


class FactorError(QuantlabError):
    """Raised for factor registry / computation configuration errors."""


@dataclass(frozen=True)
class FactorWindowConfig:
    """Observation window and missing-value policy for factor computation.

    ``trading_days`` uses the exchange trading calendar: a window of ``w``
    trading days means the exact calendar date ``t-w`` trading rows earlier.
    Missing bars inside the window are null (never silently replaced), unless
    ``missing_policy='carry'`` and the distance to the last available bar is at
    most ``max_staleness`` trading days (values are flagged).

    ``valid_observations`` uses the last ``w`` valid bar rows for the symbol;
    missing/suspended days do not consume observations, which can stretch the
    lookback across long suspensions.  ``max_calendar_span`` caps the calendar
    span of the window (covering both modes).  If ``max_calendar_span`` is
    None there is no cap (legacy Phase 2 behaviour); the research engine uses
    :func:`default_max_calendar_span` by default.
    """

    window_mode: str = "valid_observations"
    window: int | None = None
    min_observations: int | None = None
    max_calendar_span: int | None = None
    max_staleness: int = 0
    missing_policy: str = "drop"

    def __post_init__(self) -> None:
        if self.window_mode not in VALID_WINDOW_MODES:
            raise FactorError(
                f"window_mode must be one of {VALID_WINDOW_MODES}, got {self.window_mode!r}"
            )
        if self.missing_policy not in VALID_MISSING_POLICIES:
            raise FactorError(
                f"missing_policy must be one of {VALID_MISSING_POLICIES}, "
                f"got {self.missing_policy!r}"
            )
        if self.window is not None and int(self.window) < 1:
            raise FactorError("window must be >= 1")
        if self.min_observations is not None and int(self.min_observations) < 1:
            raise FactorError("min_observations must be >= 1")
        if (
            self.window is not None
            and self.min_observations is not None
            and int(self.min_observations) > int(self.window)
        ):
            raise FactorError("min_observations cannot exceed window")
        if self.max_calendar_span is not None and int(self.max_calendar_span) < 1:
            raise FactorError("max_calendar_span must be >= 1")
        if int(self.max_staleness) < 0:
            raise FactorError("max_staleness must be >= 0")

    def to_dict(self) -> dict[str, Any]:
        return {
            "window_mode": self.window_mode,
            "window": self.window,
            "min_observations": self.min_observations,
            "max_calendar_span": self.max_calendar_span,
            "max_staleness": self.max_staleness,
            "missing_policy": self.missing_policy,
        }


def default_max_calendar_span(window: int) -> int:
    """Default calendar-span cap for a window (trading days -> calendar days).

    ``ceil(1.6 * window) + 20`` calendar days: ~52 days for window=20, ~420 for
    window=250.  Normal trading calendars fit comfortably; a stock resuming
    after a half-year suspension does not silently reuse a stale price.
    """
    return int(-(-(1.6 * int(window)) // 1) + 20)


@dataclass(frozen=True)
class FactorDefinition:
    """Complete metadata for one registered factor factor_id."""

    factor_id: str
    name: str
    display_name: str
    description: str
    category: str
    formula: str
    required_fields: tuple[str, ...]
    parameters: tuple[tuple[str, Any], ...]
    lookback: int
    min_observations: int
    direction: str
    frequency: str = "daily"
    version: str = "1.0.0"
    author: str = "quantlab"
    created_at: str = "2026-01-01"
    source: str = "builtin"
    hypothesis: str = ""
    dependency: tuple[str, ...] = ()
    implementation_kind: str = ""
    enabled: bool = True
    notes: str = ""
    # "available" | "unavailable" (missing required historical data; never fabricated)
    data_availability: str = "available"

    def __post_init__(self) -> None:
        if not self.factor_id:
            raise FactorError("factor_id is required")
        if self.direction not in VALID_DIRECTIONS:
            raise FactorError(
                f"direction must be one of {VALID_DIRECTIONS}, got {self.direction!r}"
            )
        if int(self.lookback) < 1:
            raise FactorError("lookback must be >= 1")
        if int(self.min_observations) < 1 or int(self.min_observations) > int(self.lookback):
            raise FactorError("min_observations must be in [1, lookback]")
        if int(self.min_observations) > int(self.window):
            raise FactorError(
                f"min_observations={self.min_observations} cannot exceed window={self.window}"
            )
        if self.frequency != "daily":
            raise FactorError("only daily frequency is supported")

    def params_dict(self) -> dict[str, Any]:
        return dict(self.parameters)

    def param(self, key: str, default: Any = None) -> Any:
        return self.params_dict().get(key, default)

    @property
    def window(self) -> int:
        return int(self.params_dict().get("window", self.lookback))

    @property
    def implementation_hash(self) -> str:
        """Deterministic hash of formula, handler, version and parameters.

        Any change to the factor identity, implementation handler, version,
        formula text or parameters produces a new hash and invalidates caches.
        """
        blob = {
            "factor_id": self.factor_id,
            "version": self.version,
            "formula": self.formula,
            "implementation_kind": self.implementation_kind,
            "parameters": self.params_dict(),
            "lookback": int(self.lookback),
            "min_observations": int(self.min_observations),
        }
        canonical = json.dumps(blob, ensure_ascii=False, sort_keys=True, default=str)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def to_dict(self) -> dict[str, Any]:
        return {
            "factor_id": self.factor_id,
            "name": self.name,
            "display_name": self.display_name,
            "description": self.description,
            "category": self.category,
            "formula": self.formula,
            "required_fields": list(self.required_fields),
            "parameters": self.params_dict(),
            "lookback": int(self.lookback),
            "min_observations": int(self.min_observations),
            "direction": self.direction,
            "frequency": self.frequency,
            "version": self.version,
            "author": self.author,
            "created_at": self.created_at,
            "source": self.source,
            "hypothesis": self.hypothesis,
            "dependency": list(self.dependency),
            "implementation_kind": self.implementation_kind,
            "enabled": bool(self.enabled),
            "implementation_hash": self.implementation_hash,
            "notes": self.notes,
            "data_availability": self.data_availability,
        }


def resolve_definition(
    definition: FactorDefinition,
    *,
    parameters: Mapping[str, Any] | None = None,
    window: int | None = None,
    min_observations: int | None = None,
    lookback: int | None = None,
) -> FactorDefinition:
    """Return a copy with parameter / window overrides applied.

    ``window`` (or ``parameters['window']``) overrides the window; ``lookback``
    keeps the same ``lookback - window`` offset as the base definition (e.g.
    volatility lookback = window + 1, reversal lookback = window) and
    ``min_observations`` scales with the window when it equalled the base
    window, so parameterised variants never crash on ``min_samples > window``.
    Explicit ``min_observations`` larger than the new window raises.
    """
    params = definition.params_dict()
    old_window = int(params.get("window", definition.lookback))
    old_lookback = int(definition.lookback)
    offset = old_lookback - old_window
    old_min = int(definition.min_observations)
    explicit_min: int | None = min_observations
    if parameters:
        params.update({str(k): v for k, v in parameters.items()})
        if explicit_min is None and "min_observations" in parameters:
            explicit_min = int(parameters["min_observations"])
    if window is not None:
        params["window"] = int(window)
    new_window = int(params.get("window", old_window))
    if new_window < 1:
        raise FactorError("window must be >= 1")
    if lookback is not None:
        new_lookback = int(lookback)
    elif new_window != old_window:
        new_lookback = new_window + offset
    else:
        new_lookback = old_lookback
    if explicit_min is not None:
        new_min_obs = int(explicit_min)
    elif new_window == old_window:
        new_min_obs = old_min
    elif old_min == old_window:
        new_min_obs = new_window
    else:
        new_min_obs = min(old_min, new_window)
    if new_min_obs > new_window:
        raise FactorError(
            f"min_observations={new_min_obs} cannot exceed window={new_window}"
        )
    if new_min_obs > new_lookback:
        new_min_obs = new_lookback
    if new_lookback < new_min_obs:
        new_lookback = new_min_obs
    if new_lookback < 1:
        raise FactorError("lookback must be >= 1")
    return replace(
        definition,
        parameters=tuple(sorted((k, v) for k, v in params.items())),
        lookback=new_lookback,
        min_observations=new_min_obs,
        version=definition.version,
    )


def definition_from_dict(payload: Mapping[str, Any]) -> FactorDefinition:
    """Build a definition from a YAML/JSON mapping (auto-discovery / custom factors)."""
    data = dict(payload)
    if "factor_id" not in data and "id" in data:
        data["factor_id"] = data["id"]
    fid = str(data.get("factor_id") or data.get("name") or "").strip()
    if not fid:
        raise FactorError("factor YAML must define `id` or `factor_id`")
    params = data.get("parameters") or {}
    if not isinstance(params, Mapping):
        raise FactorError("`parameters` must be a mapping")
    params = dict(params)
    lookback = int(data.get("lookback") or params.get("window") or 1)
    default_min = int(data.get("min_observations") or params.get("min_observations") or lookback)
    min_obs = int(data.get("min_observations", default_min))
    required = data.get("required_fields") or []
    if isinstance(required, str):
        required = [required]
    deps = data.get("dependency") or []
    if isinstance(deps, str):
        deps = [deps]
    kind = str(data.get("implementation_kind") or data.get("kind") or data.get("category") or "")
    direction = str(data.get("direction") or "higher_is_better")
    if direction in ("higher", "higher_is_better", True):
        direction = "higher_is_better"
    if direction in ("lower", "lower_is_better", False):
        direction = "lower_is_better"
    return FactorDefinition(
        factor_id=fid,
        name=str(data.get("name") or fid),
        display_name=str(data.get("display_name") or data.get("name") or fid),
        description=str(data.get("description") or ""),
        category=str(data.get("category") or "custom"),
        formula=str(data.get("formula") or ""),
        required_fields=tuple(str(x) for x in required),
        parameters=tuple(sorted(params.items())),
        lookback=lookback,
        min_observations=min_obs,
        direction=direction,
        frequency=str(data.get("frequency") or "daily"),
        version=str(data.get("version") or "1.0.0"),
        author=str(data.get("author") or "custom"),
        created_at=str(data.get("created_at") or dt.date.today().isoformat()),
        source=str(data.get("source") or "custom"),
        hypothesis=str(data.get("hypothesis") or ""),
        dependency=tuple(str(x) for x in deps),
        implementation_kind=kind,
        enabled=bool(data.get("enabled", True)),
        notes=str(data.get("notes") or ""),
        data_availability=str(data.get("data_availability") or "available"),
    )


class FactorRegistry:
    """Register / discover / list / disable / export factor definitions."""

    def __init__(self) -> None:
        self._definitions: dict[str, FactorDefinition] = {}
        self._aliases: dict[str, str] = {}
        self._disabled: set[str] = set()

    # ----------------------------------------------------------- mutation
    def register(
        self,
        definition: FactorDefinition | Mapping[str, Any],
        *,
        aliases: Iterable[str] = (),
        overwrite: bool = False,
    ) -> FactorDefinition:
        defn = (
            definition
            if isinstance(definition, FactorDefinition)
            else definition_from_dict(definition)
        )
        if defn.factor_id in self._definitions and not overwrite:
            raise FactorError(f"factor {defn.factor_id!r} is already registered")
        self._definitions[defn.factor_id] = defn
        for alias in aliases:
            self._aliases[str(alias).strip().lower()] = defn.factor_id
        return defn

    def add_alias(self, alias: str, factor_id: str) -> None:
        if factor_id not in self._definitions:
            raise FactorError(f"cannot alias unknown factor {factor_id!r}")
        self._aliases[alias.strip().lower()] = factor_id

    def disable(self, factor_id: str) -> None:
        key = self.resolve_id(factor_id)
        self._disabled.add(key)

    def enable(self, factor_id: str) -> None:
        key = self.resolve_id(factor_id)
        self._disabled.discard(key)

    # ------------------------------------------------------------- lookup
    def resolve_id(self, name: str) -> str:
        key = str(name).strip().lower().replace("-", "_").replace(" ", "_")
        if key in self._definitions:
            return key
        if key in self._aliases:
            return self._aliases[key]
        raise FactorError(
            f"unknown factor {name!r}; available: {', '.join(sorted(self._definitions))}"
        )

    def get(
        self,
        name: str,
        *,
        allow_disabled: bool = False,
    ) -> FactorDefinition:
        key = self.resolve_id(name)
        if key in self._disabled and not allow_disabled:
            raise FactorError(f"factor {key!r} is disabled")
        return self._definitions[key]

    def is_disabled(self, name: str) -> bool:
        return self.resolve_id(name) in self._disabled

    def list(
        self,
        *,
        include_disabled: bool = False,
        category: str | None = None,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for key in sorted(self._definitions):
            disabled = key in self._disabled
            if disabled and not include_disabled:
                continue
            defn = self._definitions[key]
            if category and defn.category != category:
                continue
            row = defn.to_dict()
            row["disabled"] = disabled
            out.append(row)
        return out

    def categories(self) -> list[str]:
        return sorted({d.category for d in self._definitions.values()})

    def count(self, include_disabled: bool = False) -> int:
        if include_disabled:
            return len(self._definitions)
        return len(self._definitions) - len(self._disabled)

    # ------------------------------------------------------- yaml / export
    def load_yaml(
        self, path: Path, *, aliases: Iterable[str] = (), overwrite: bool = False
    ) -> list[FactorDefinition]:
        p = Path(path)
        files = sorted(p.glob("*.yaml")) + sorted(p.glob("*.yml")) if p.is_dir() else [p]
        loaded: list[FactorDefinition] = []
        for file in files:
            raw = yaml.safe_load(file.read_text(encoding="utf-8"))
            items = raw.get("factors", []) if isinstance(raw, Mapping) and "factors" in raw else [raw]
            if isinstance(items, Mapping):
                items = [items]
            for item in items or []:
                if not isinstance(item, Mapping):
                    raise FactorError(f"{file}: factor YAML must be a mapping")
                loaded.append(self.register(item, aliases=aliases, overwrite=overwrite))
        return loaded

    def export_yaml(self, factor_id: str, path: Path | None = None) -> str:
        defn = self.get(factor_id, allow_disabled=True)
        payload = defn.to_dict()
        payload.pop("implementation_hash", None)
        payload.pop("disabled", None)
        text = yaml.safe_dump(payload, allow_unicode=True, sort_keys=False)
        if path is not None:
            p = Path(path)
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text, encoding="utf-8")
        return text


DEFAULT_REGISTRY = FactorRegistry()


def get_default_registry() -> FactorRegistry:
    """Return the global registry, lazily populated with built-in factors."""
    if DEFAULT_REGISTRY.count(include_disabled=True) == 0:
        from quantlab.factors.library import builtin_definitions

        for defn in builtin_definitions():
            if defn.factor_id not in DEFAULT_REGISTRY._definitions:
                DEFAULT_REGISTRY.register(defn)
        from quantlab.factors.registry import FACTOR_ALIASES, FACTOR_SPECS

        for alias, target in FACTOR_ALIASES.items():
            if target in DEFAULT_REGISTRY._definitions:
                DEFAULT_REGISTRY.add_alias(alias, target)
        for legacy in FACTOR_SPECS.values():
            if legacy.name in DEFAULT_REGISTRY._definitions:
                DEFAULT_REGISTRY.add_alias(legacy.name, legacy.name)
    return DEFAULT_REGISTRY
