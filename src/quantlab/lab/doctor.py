"""Top-level `quantlab doctor` environment/capability diagnostics (read-only)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from quantlab import __version__
from quantlab.storage.store import DataStore

_REQUIRED_DATASETS = ("trade_calendar", "stock_list", "stock_bars", "adj_factors", "stock_dividends")
_USEFUL_DATASETS = ("index_bars", "industry_csrc", "float_shares_daily", "share_capital", "delistings")


def _check(cid: str, status: str, detail: str, **extra: Any) -> dict[str, Any]:
    return {"check_id": cid, "status": status, "detail": detail, **extra}


def _dir_writable(path: Path) -> bool:
    p = path
    while not p.exists() and p.parent != p:
        p = p.parent
    return p.exists() and os.access(p, os.W_OK | os.X_OK)


def run_doctor(settings: Any, *, require_real: bool = False) -> dict[str, Any]:
    checks: list[dict[str, Any]] = []
    warnings: list[str] = []
    next_actions: list[str] = []
    data_dir = Path(settings.data_dir)
    art_dir = Path(settings.artifacts_dir)
    checks.append(_check("package_version", "PASS", f"quantlab {__version__}"))
    if not data_dir.exists():
        checks.append(_check("data_dir", "FAIL", f"data directory not found: {data_dir}", next_action="Set --data-dir / QUANTLAB_DATA_DIR to a populated warehouse"))
        next_actions.append("uv run quantlab data init && uv run quantlab data sync --datasets reference")
        data_version = None
        datasets: dict[str, Any] = {}
    else:
        checks.append(_check("data_dir", "PASS", str(data_dir)))
        store = DataStore(settings)
        try:
            data_version = store.compute_data_version(record=False)
            checks.append(_check("data_version", "PASS", str(data_version)))
        except Exception as exc:  # noqa: BLE001
            data_version = None
            checks.append(_check("data_version", "FAIL", f"cannot compute data version: {type(exc).__name__}: {exc}"))
        datasets = {}
        try:
            for name in _REQUIRED_DATASETS + _USEFUL_DATASETS:
                files = store.dataset_files(name)
                datasets[name] = bool(files)
        except Exception as exc:  # noqa: BLE001
            checks.append(_check("datasets", "WARN", f"dataset listing failed: {type(exc).__name__}: {exc}"))
        missing_req = [n for n in _REQUIRED_DATASETS if not datasets.get(n)]
        if missing_req:
            checks.append(_check("required_datasets", "FAIL", f"missing required datasets: {missing_req}"))
            next_actions.append("uv run quantlab data sync --datasets stock_bars,adj_factors,stock_dividends")
        else:
            checks.append(_check("required_datasets", "PASS", f"{len(_REQUIRED_DATASETS)} required datasets present"))
        missing_useful = [n for n in _USEFUL_DATASETS if not datasets.get(n)]
        if missing_useful:
            checks.append(_check("optional_datasets", "WARN", f"optional datasets missing: {missing_useful}"))
            warnings.append(f"optional datasets missing: {missing_useful}")
        gaps_count = 0
        try:
            gaps_count = len(store.db.list_gaps())
        except Exception:  # noqa: BLE001
            gaps_count = 0
        checks.append(_check("recorded_gaps", "PASS" if gaps_count == 0 else "WARN", f"{gaps_count} recorded data gaps (see `quantlab data describe`/`data quality`)"))
        if gaps_count:
            warnings.append(f"{gaps_count} recorded data gaps; run `quantlab data describe --dataset stock_bars --json` for limitations")
    art_r = art_dir.resolve()
    data_r = data_dir.resolve()
    if art_r == data_r or art_r.is_relative_to(data_r) or data_r.is_relative_to(art_r):
        detail = (
            "artifacts_dir equals data_dir; research writes would overlap the read-only warehouse"
            if art_r == data_r
            else f"artifacts_dir ({art_r}) and data_dir ({data_r}) overlap (nested); research writes must be separate"
        )
        checks.append(_check("isolation", "FAIL", detail))
    else:
        checks.append(_check("isolation", "PASS", f"artifacts_dir={art_r} separate from data_dir={data_r}"))
    writable = _dir_writable(art_dir)
    checks.append(_check("artifacts_dir_writable", "PASS" if writable else "FAIL", str(art_dir)))
    if not writable:
        next_actions.append(f"Create/write artifacts dir: {art_dir}")
    try:
        from quantlab.engine import operators as ops

        summary = ops.get_registry().summary()
        checks.append(_check("operators", "PASS", f"{summary.get('n_available')} available / {summary.get('n_operators')} operators ({summary.get('n_unavailable')} unavailable)", metrics=summary))
        if summary.get("n_unavailable"):
            warnings.append(f"{summary.get('n_unavailable')} operators unavailable (never silently substituted; see `quantlab capabilities --json`)")
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("operators", "WARN", f"operator registry failed: {type(exc).__name__}: {exc}"))
    try:
        from quantlab.factors import list_all_factors

        n_factors = len(list_all_factors())
        checks.append(_check("registered_factors", "PASS", f"{n_factors} registered factors"))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("registered_factors", "WARN", f"factor registry failed: {type(exc).__name__}: {exc}"))
    try:
        from quantlab.agent import tools as tools_mod

        checks.append(_check("agent_tools", "PASS", f"{len(tools_mod.list_tools())} tool descriptors (`quantlab tools list --json`)"))
    except Exception as exc:  # noqa: BLE001
        checks.append(_check("agent_tools", "WARN", f"tool registry failed: {type(exc).__name__}: {exc}"))
    checks.append(_check("research_workspace", "PASS" if writable else "WARN", f"workspace root: {art_dir / 'research'} (directory isolation only; NOT an OS sandbox)"))
    if require_real and not any(datasets.get(n) for n in ("stock_bars",)):
        checks.append(_check("real_data", "FAIL", "require-real requested but stock_bars is absent"))
    failed = [c for c in checks if c["status"] == "FAIL"]
    warned = [c for c in checks if c["status"] == "WARN"]
    status = "ok" if not failed else "error"
    if not failed and not warned:
        summary_text = f"doctor ok: {len(checks)} checks passed"
    elif not failed:
        summary_text = f"doctor ok with {len(warned)} warning(s): {len(checks)} checks"
    else:
        summary_text = f"doctor failed: {len(failed)} failed, {len(warned)} warned of {len(checks)} checks"
    return {
        "status": status,
        "ok": not failed,
        "summary": summary_text,
        "data_version": data_version,
        "checks": checks,
        "metrics": {
            "n_checks": len(checks),
            "n_failed": len(failed),
            "n_warnings": len(warned),
            "data_version": data_version,
        },
        "warnings": warnings,
        "errors": [{"code": "E_DOCTOR_FAILED", "message": c["detail"], "detail": c} for c in failed],
        "next_actions": next_actions,
        "capabilities": {
            "research_commands": [
                "quantlab capabilities --json",
                "quantlab data catalog|describe|quality [--json]",
                "quantlab factor list|describe|evaluate|neutralize|correlate|validate [--json]",
                "quantlab lab backtest run|status|results|compare [--json]",
                "quantlab lab experiment create|list|show|compare|reproduce|import-study [--json]",
                "quantlab lab report generate|inspect|export [--json]",
                "quantlab lab quality validate|audit|bias-check [--json]",
            ],
            "skills_router": "skills/quantlab/SKILL.md",
        },
    }


__all__ = ["run_doctor"]
