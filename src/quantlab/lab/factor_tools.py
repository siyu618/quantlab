"""Generic factor research: arbitrary safe expressions, PIT neutralisation and correlation.

Reuses the Phase 4.1 safe expression engine (``quantlab.engine.expressions``),
the shared PIT research panel loader, Phase 4.1 forward-return labels and
analytics.  No factor-specific branches: any supported expression works.
"""

from __future__ import annotations

import datetime as dt
import json
import time
from pathlib import Path
from typing import Any

import numpy as np

from quantlab.engine import analytics as an
from quantlab.engine.executor import _truncate_panel
from quantlab.engine.expressions import (
    FIELDS,
    _rank01_row,
    evaluate_dense,
    expression_deps,
    expression_hash,
    normalize_expression,
    parse_expression,
)
from quantlab.engine.spec_v2 import UNIVERSE_DEFAULTS
from quantlab.experiments.low_liquidity_research import (
    execution_aware_forward_returns,
    load_research_panel,
)
from quantlab.timeutil import parse_date

OVERLAY_REL = "research/phase3_5/remediation/float_shares_remediated.parquet"

CONTROL_ALIASES = {
    "cap": "log_market_cap",
    "size": "log_market_cap",
    "market_cap": "log_market_cap",
    "float_cap": "log_float_market_cap",
    "float_market_cap": "log_float_market_cap",
    "industry": "industry",
    "sector": "industry",
    "liquidity": 'existing_factor(factor="amount_mean_20")',
    "amount": 'existing_factor(factor="amount_mean_20")',
    "liq": 'existing_factor(factor="amount_mean_20")',
}
_CONTROL_ALIASES = CONTROL_ALIASES
DEFAULT_UNIVERSE = {k: (list(v) if isinstance(v, list) else v) for k, v in UNIVERSE_DEFAULTS.items()}

_SIGNAL_SPACING_DAYS = {"daily": 1, "biweekly": 10, "weekly": 5, "monthly": 21}


def _overlap_aware_hac_lag(horizon: int, frequency: str, *, base_lag: int = 4) -> int:
    """Newey-West lag at least the label overlap implied by horizon and signal spacing."""
    import math

    spacing = _SIGNAL_SPACING_DAYS.get(str(frequency).lower(), 5)
    overlap_lag = int(math.ceil(max(int(horizon), 1) / spacing))
    return max(int(base_lag), overlap_lag)


def _control_expr(token: str) -> str:
    tok = str(token).strip()
    if not tok:
        raise ValueError("empty neutralization control")
    if tok in _CONTROL_ALIASES:
        return _CONTROL_ALIASES[tok]
    if tok in FIELDS:
        return tok
    if tok.startswith("existing_factor(") or "(" in tok:
        return tok
    try:
        from quantlab.factors.registry import normalize_factor

        normalize_factor(tok)
        return f'existing_factor(factor="{tok}")'
    except Exception as exc:  # noqa: BLE001
        raise ValueError(
            f"unknown neutralization control {tok!r}; use a field ({', '.join(sorted(FIELDS))}), "
            "an alias (cap/size/float_cap/industry/liquidity), or a registered factor id"
        ) from exc


def build_expression(
    *,
    expression: str | None = None,
    factor: str | None = None,
    neutralization: list[str] | None = None,
) -> tuple[str, dict[str, Any]]:
    if not expression and not factor:
        raise ValueError("provide --expression and/or --factor")
    base = str(expression).strip() if expression else ""
    if factor:
        if base:
            raise ValueError("provide either --expression or --factor, not both")
        base = f'existing_factor(factor="{factor}")'
    controls = [c for c in (neutralization or []) if str(c).strip()]
    if controls:
        ctrl_exprs = [_control_expr(c) for c in controls]
        expr = f"neutralize({base}, {', '.join(ctrl_exprs)})"
    else:
        expr = base
    ast = normalize_expression(parse_expression(expr))
    meta = {
        "base_expression": base,
        "neutralization": controls,
        "expression": expr,
        "expression_hash": expression_hash(ast),
        "dependencies": expression_deps(ast),
        "ast": ast,
    }
    return expr, meta


def validate_expression(expression: str) -> dict[str, Any]:
    ast = normalize_expression(parse_expression(expression))
    return {
        "valid": True,
        "expression": expression,
        "normalized_expression": expression,
        "expression_hash": expression_hash(ast),
        "dependencies": expression_deps(ast),
        "ast": ast,
    }


def _load_panel(store: Any, start: dt.date, end: dt.date, warmup_days: int) -> Any:
    overlay = None
    op = Path(store.settings.artifacts_dir) / OVERLAY_REL
    if op.exists():
        try:
            from quantlab.data.remediation import load_overlay

            overlay = load_overlay(op)
        except Exception:  # noqa: BLE001
            overlay = None
    return load_research_panel(
        store,
        start_date=start,
        end_date=end,
        warmup_calendar_days=max(int(warmup_days), 0),
        label_buffer_days=45,
        float_shares_overlay=overlay,
    )


def _signal_rows(panel: Any, start: dt.date, end: dt.date, frequency: str) -> list[int]:
    freq = str(frequency or "weekly").lower()
    if freq == "daily":
        return [i for i, d in enumerate(panel.calendar) if start <= d <= end]
    if freq not in ("weekly", "monthly"):
        raise ValueError("frequency must be daily | weekly | monthly")
    pairs = an.signal_schedule(panel, start, end, frequency=freq)
    return [int(p["signal_row"]) for p in pairs]


def _finite_stats(arr: np.ndarray) -> dict[str, Any]:
    vals = arr[np.isfinite(arr)]
    if vals.size == 0:
        return {"n": 0}
    return {
        "n": int(vals.size),
        "mean": float(np.mean(vals)),
        "std": float(np.std(vals)),
        "p01": float(np.percentile(vals, 1)),
        "p50": float(np.percentile(vals, 50)),
        "p99": float(np.percentile(vals, 99)),
    }


def _turnover(
    dense: np.ndarray, mask: np.ndarray, rows: list[int], *, top_n: int, direction: str
) -> dict[str, Any]:
    picks: list[set[int]] = []
    for r in rows:
        ok = mask[r] & np.isfinite(dense[r])
        idx = np.flatnonzero(ok)
        if idx.size < max(int(top_n), 2):
            continue
        vals = dense[r][idx]
        order = np.argsort(vals, kind="mergesort")
        if str(direction).lower().startswith("desc"):
            order = order[::-1]
        picks.append(set(int(x) for x in idx[order[: int(top_n)]]))
    if len(picks) < 2:
        return {"n_rebalances": len(picks), "mean_one_way_turnover": None}
    turns = [1.0 - len(picks[i] & picks[i - 1]) / float(len(picks[i - 1])) for i in range(1, len(picks))]
    return {
        "top_n": int(top_n),
        "direction": direction,
        "n_rebalances": len(picks),
        "mean_one_way_turnover": float(np.mean(turns)),
        "median_one_way_turnover": float(np.median(turns)),
        "mean_one_way_turnover_per_rebalance_pct": float(np.mean(turns) * 100.0),
    }


def _lookahead_check(
    panel: Any, ast: dict[str, Any], start: dt.date, end: dt.date,
    eligibility: np.ndarray | None = None,
) -> dict[str, Any]:
    rows = [i for i, d in enumerate(panel.calendar) if start <= d <= end]
    if len(rows) < 10:
        return {"passed": None, "reason": "window too short for truncation test", "tolerance": 1e-5}
    cutoff = rows[len(rows) // 2]
    full = evaluate_dense(ast, panel, eligibility=eligibility)
    trunc = _truncate_panel(panel, cutoff)
    trunc_elig = eligibility[:cutoff + 1] if eligibility is not None else None
    trunc_vals = evaluate_dense(ast, trunc, eligibility=trunc_elig)
    n = cutoff + 1
    a = full[:n]
    b = trunc_vals[:n]
    fa = np.isfinite(a)
    fb = np.isfinite(b)
    both = fa & fb
    mismatch = int((fa != fb).sum())
    max_abs = float(np.max(np.abs(a[both] - b[both]))) if both.any() else 0.0
    passed = bool(mismatch == 0 and max_abs <= 1e-5)
    return {
        "passed": passed,
        "method": "recompute expression on panel truncated at midpoint; compare all prior rows",
        "cutoff_date": panel.calendar[cutoff].isoformat(),
        "rows_compared": int(n),
        "max_abs_diff": max_abs,
        "nan_pattern_mismatch": mismatch,
        "tolerance": 1e-5,
    }


def evaluate_dense_on_panel(
    store: Any,
    panel: Any,
    dense: np.ndarray,
    meta: dict[str, Any],
    *,
    factor_id: str | None,
    start_d: dt.date,
    end_d: dt.date,
    horizon: int = 5,
    decay_horizons: list[int] | None = None,
    quantiles: int = 5,
    frequency: str = "weekly",
    top_n: int = 30,
    direction: str = "ascending",
    min_names: int = 30,
    mask: np.ndarray | None = None,
    lookahead: dict[str, Any] | None = None,
    universe: dict[str, Any] | None = None,
    output_path: Path | str | None = None,
    t0: float | None = None,
    extra_warnings: list[str] | None = None,
) -> dict[str, Any]:
    """Shared analytics for any dense factor array aligned to ``panel`` semantics.

    Used both by expression evaluation (``evaluate_factor``) and by Python
    custom factors (after execution through the reviewed-code backend).  Forward
    returns are computed here (evaluation only), never inside factor code.
    """
    t0 = time.perf_counter() if t0 is None else t0
    un = dict(DEFAULT_UNIVERSE)
    if universe:
        un.update({k: v for k, v in universe.items() if v is not None})
    if mask is None:
        mask = an.eligible_mask(panel, un)
    dense = np.asarray(dense, dtype=np.float64)
    window_rows = [i for i, d in enumerate(panel.calendar) if start_d <= d <= end_d]
    in_window = np.zeros(panel.n_days, dtype=bool)
    in_window[window_rows] = True
    elig_window = mask & in_window[:, None]
    finite = np.isfinite(dense) & mask
    total_eligible = int(elig_window.sum())
    valid_stock_days = int((finite & in_window[:, None]).sum())
    dates_with_data = int((finite[window_rows].sum(axis=1) >= int(min_names)).sum())
    coverage = {
        "eligible_stock_days": total_eligible,
        "valid_factor_stock_days": valid_stock_days,
        "coverage_ratio": float(valid_stock_days / total_eligible) if total_eligible else None,
        "missing_ratio": float(1.0 - valid_stock_days / total_eligible) if total_eligible else None,
        "n_window_dates": len(window_rows),
        "dates_with_min_names": dates_with_data,
        "date_coverage_ratio": float(dates_with_data / len(window_rows)) if window_rows else None,
        "mean_valid_names_per_date": float(np.mean((finite & in_window[:, None]).sum(axis=1))) if window_rows else None,
    }
    rows = _signal_rows(panel, start_d, end_d, frequency)
    date_strs = [panel.calendar[r].isoformat() for r in rows]
    feat_sig = dense[np.asarray(rows, dtype=np.int64)] if rows else np.zeros((0, panel.n_syms))
    elig_sig = mask[np.asarray(rows, dtype=np.int64)] if rows else np.zeros((0, panel.n_syms), dtype=bool)
    hs = sorted(set([int(horizon)] + [int(h) for h in (decay_horizons or [])]))
    ic_by_horizon: dict[str, Any] = {}
    for h in hs:
        if h <= 0:
            continue
        fwd_full = execution_aware_forward_returns(panel, h)
        fwd_sig = fwd_full[np.asarray(rows, dtype=np.int64)] if rows else np.zeros((0, panel.n_syms))
        mask_dates = an.label_valid_mask(panel, rows, h, end_d)
        if int(mask_dates.sum()) == 0:
            ic_by_horizon[str(h)] = {"n_dates": 0, "warning": "not enough forward window inside sample"}
            continue
        hac_lag = _overlap_aware_hac_lag(h, frequency)
        res, _ = an.rank_ic_analysis(
            feat_sig, fwd_sig, elig_sig, mask_dates, date_strs, min_names=min_names, hac_lag=hac_lag,
        )
        res["hac_lag_policy"] = {
            "base_lag": 4, "overlap_aware_lag": hac_lag, "horizon_days": h,
            "signal_spacing_days": _SIGNAL_SPACING_DAYS.get(str(frequency).lower(), 5),
            "rule": "max(base_lag, ceil(horizon_days / signal_spacing_days))",
        }
        ic_by_horizon[str(h)] = res
    primary_h = str(int(horizon))
    quant = {}
    if primary_h in ic_by_horizon and (ic_by_horizon[primary_h].get("rank_ic") or {}).get("n_dates"):
        fwd_full = execution_aware_forward_returns(panel, int(horizon))
        fwd_sig = fwd_full[np.asarray(rows, dtype=np.int64)]
        mask_dates = an.label_valid_mask(panel, rows, int(horizon), end_d)
        q = an.quantiles(
            feat_sig, fwd_sig, elig_sig, mask_dates, n_groups=int(quantiles),
            min_names=max(int(min_names), 50), horizon_days=int(horizon), frequency=str(frequency),
        )
        quant = {
            k: q.get(k)
            for k in (
                "n_groups", "direction", "horizon_days", "signal_spacing_days", "frequency",
                "overlapping_forward_returns", "non_overlap_stride_signal_dates", "periods_per_year",
                "metrics_basis", "overlap_warning",
                "group_annualized_return", "group_mean_weekly_return", "group_mean_period_return",
                "group_mean_overlapping_forward_return",
                "group_cumulative_theoretical_return", "group_sharpe", "group_max_drawdown",
                "group_1_minus_last", "monotonicity_spearman_mean", "monotonicity_positive_rate",
                "n_obs_dates", "n_non_overlap_periods", "note",
            )
            if k in q
        }
        quant["monotonicity"] = {
            "spearman_mean": q.get("monotonicity_spearman_mean"),
            "positive_rate": q.get("monotonicity_positive_rate"),
            "note": "cross-sectional Spearman correlation between group index and group mean forward return per date (Spearman mean; positive rate = share of dates > 0)",
        }
    turnover = _turnover(dense, mask, rows, top_n=top_n, direction=direction)
    result = {
        "factor_id": factor_id,
        "expression": meta.get("expression"),
        "base_expression": meta.get("base_expression"),
        "neutralization": meta.get("neutralization") or [],
        "expression_hash": meta.get("expression_hash"),
        "dependencies": meta.get("dependencies") or {},
        "data_version": getattr(panel, "data_version", None),
        "start": start_d.isoformat(),
        "end": end_d.isoformat(),
        "frequency": frequency,
        "horizon": int(horizon),
        "universe": un,
        "coverage": coverage,
        "factor_stats": _finite_stats(dense[window_rows]),
        "ic": ic_by_horizon,
        "primary_ic": ic_by_horizon.get(primary_h),
        "hac_lag_policy": {
            "method": "Newey-West Bartlett HAC",
            "base_lag": 4,
            "signal_spacing_days": _SIGNAL_SPACING_DAYS.get(str(frequency).lower(), 5),
            "rule": "lag = max(4, ceil(horizon_days / signal_spacing_days)) per horizon",
            "lags": {str(h): _overlap_aware_hac_lag(h, frequency) for h in hs if h > 0},
        },
        "quantiles": quant,
        "turnover": turnover,
        "lookahead": lookahead,
        "neutralization_pit_note": (
            "size/industry/liquidity controls use PIT fields (float-cap overlay estimated for delisted names; "
            "PIT CSRC industry snapshots start 2015-01-30; missing values are dropped per date, never backfilled)"
        ),
        "warnings": [
            "2016-2025 history was already viewed in earlier phases; EXPLORATORY only, not independent OOS",
            *(extra_warnings or []),
        ],
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
    }
    if quant.get("overlap_warning"):
        result["warnings"].append(str(quant["overlap_warning"]))
    if lookahead is not None and lookahead.get("passed") is False:
        result["warnings"].append("lookahead truncation test FAILED: expression uses future information")
    if coverage.get("coverage_ratio") == 0:
        result["warnings"].append(
            "zero valid factor stock-days: check expression fields and PIT control availability "
            "(e.g. share_capital/float shares may be absent; controls are never backfilled)"
        )
    if output_path is not None:
        p = Path(output_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
        result["artifact_path"] = str(p)
    return result


def evaluate_factor(
    store: Any,
    *,
    expression: str | None = None,
    factor: str | None = None,
    start: str | dt.date = "2016-01-01",
    end: str | dt.date = "2025-12-31",
    horizon: int = 5,
    decay_horizons: list[int] | None = None,
    quantiles: int = 5,
    frequency: str = "weekly",
    top_n: int = 30,
    direction: str = "ascending",
    neutralization: list[str] | None = None,
    min_names: int = 30,
    warmup_days: int = 400,
    check_lookahead: bool = False,
    universe: dict[str, Any] | None = None,
    output_path: Path | str | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    start_d = parse_date(start) if isinstance(start, str) else start
    end_d = parse_date(end) if isinstance(end, str) else end
    if end_d < start_d:
        raise ValueError("--end must be >= --start")
    expr, meta = build_expression(expression=expression, factor=factor, neutralization=neutralization)
    ast = meta["ast"]
    panel = _load_panel(store, start_d, end_d, warmup_days)
    un = dict(DEFAULT_UNIVERSE)
    if universe:
        un.update({k: v for k, v in universe.items() if v is not None})
    mask = an.eligible_mask(panel, un)
    dense = evaluate_dense(ast, panel, eligibility=mask)
    lookahead = _lookahead_check(panel, ast, start_d, end_d, eligibility=mask) if check_lookahead else None
    return evaluate_dense_on_panel(
        store, panel, dense, meta, factor_id=factor, start_d=start_d, end_d=end_d,
        horizon=horizon, decay_horizons=decay_horizons, quantiles=quantiles, frequency=frequency,
        top_n=top_n, direction=direction, min_names=min_names, mask=mask, lookahead=lookahead,
        universe=universe, output_path=output_path, t0=t0,
    )


def neutralize_factor(
    store: Any,
    *,
    expression: str | None = None,
    factor: str | None = None,
    controls: list[str],
    start: str = "2016-01-01",
    end: str = "2025-12-31",
    horizon: int = 5,
    frequency: str = "weekly",
    evaluate: bool = True,
    check_lookahead: bool = False,
    min_names: int = 30,
) -> dict[str, Any]:
    if not controls:
        raise ValueError("provide at least one control (e.g. cap, industry, liquidity)")
    expr, meta = build_expression(expression=expression, factor=factor, neutralization=controls)
    out: dict[str, Any] = {
        "base_expression": meta["base_expression"],
        "controls": controls,
        "neutralized_expression": expr,
        "expression_hash": meta["expression_hash"],
        "pit_note": (
            "PIT controls only; industry uses CSRC snapshots (available from 2015-01-30); "
            "missing PIT control values drop that stock-date; current classifications are never backfilled"
        ),
    }
    if evaluate:
        ev = evaluate_factor(
            store, expression=expr, start=start, end=end, horizon=horizon,
            frequency=frequency, min_names=min_names, check_lookahead=check_lookahead,
        )
        out["evaluation"] = ev
        out["data_version"] = ev.get("data_version")
    return out


def correlate_factors(
    store: Any,
    *,
    expressions: list[str] | None = None,
    factors: list[str] | None = None,
    start: str = "2016-01-01",
    end: str = "2025-12-31",
    frequency: str = "weekly",
    min_names: int = 30,
    warmup_days: int = 400,
    output_path: Path | str | None = None,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    if not expressions and not factors:
        raise ValueError("provide --expressions (comma-separated) and/or --factors (comma-separated)")
    items: list[tuple[str, str]] = []
    for i, e in enumerate(expressions or []):
        items.append((f"expr_{i + 1}", e))
    for f in factors or []:
        items.append((f, f'existing_factor(factor="{f}")'))
    if len(items) < 2:
        raise ValueError("at least two factors/expressions are required for correlation")
    start_d = parse_date(start)
    end_d = parse_date(end)
    panel = _load_panel(store, start_d, end_d, warmup_days)
    mask = an.eligible_mask(panel, DEFAULT_UNIVERSE)
    rows = _signal_rows(panel, start_d, end_d, frequency)
    arrays: dict[str, np.ndarray] = {}
    coverage: dict[str, Any] = {}
    for name, expr in items:
        ast = normalize_expression(parse_expression(expr))
        dense = evaluate_dense(ast, panel, eligibility=mask)
        arrays[name] = dense
        finite = np.isfinite(dense) & mask
        n_ok = int((finite[rows] if rows else finite).sum())
        coverage[name] = {"expression": expr, "valid_signal_observations": n_ok, "expression_hash": expression_hash(ast)}
    names = [n for n, _ in items]
    matrix: dict[str, dict[str, Any]] = {}
    for i, a in enumerate(names):
        matrix.setdefault(a, {})
        for j, b in enumerate(names):
            if j < i:
                matrix[a][b] = matrix[b][a]
                continue
            pear_vals: list[float] = []
            rank_vals: list[float] = []
            for r in rows:
                ok = mask[r] & np.isfinite(arrays[a][r]) & np.isfinite(arrays[b][r])
                if int(ok.sum()) < int(min_names):
                    continue
                x = arrays[a][r][ok].astype(np.float64)
                y = arrays[b][r][ok].astype(np.float64)
                if np.std(x) <= 0 or np.std(y) <= 0:
                    continue
                pear_vals.append(float(np.corrcoef(x, y)[0, 1]))
                rx = _rank01_row(x)
                ry = _rank01_row(y)
                if np.std(rx) > 0 and np.std(ry) > 0:
                    rank_vals.append(float(np.corrcoef(rx, ry)[0, 1]))
            def _summ(vals: list[float]) -> dict[str, Any]:
                if not vals:
                    return {"n_dates": 0}
                arr = np.asarray(vals, dtype=np.float64)
                return {
                    "n_dates": int(arr.size),
                    "mean": float(np.mean(arr)),
                    "std": float(np.std(arr)),
                    "median": float(np.median(arr)),
                    "min": float(np.min(arr)),
                    "max": float(np.max(arr)),
                    "positive_rate": float(np.mean(arr > 0)),
                }
            matrix[a][b] = {"pearson": _summ(pear_vals), "rank": _summ(rank_vals)}
    out = {
        "data_version": getattr(panel, "data_version", None),
        "start": start_d.isoformat(),
        "end": end_d.isoformat(),
        "frequency": frequency,
        "items": coverage,
        "correlation_matrix": matrix,
        "elapsed_seconds": round(time.perf_counter() - t0, 3),
        "warnings": ["2016-2025 history is EXPLORATORY; correlation is in-sample historical"],
    }
    if output_path is not None:
        p = Path(output_path)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
        out["artifact_path"] = str(p)
    return out


__all__ = [
    "DEFAULT_UNIVERSE",
    "build_expression",
    "correlate_factors",
    "evaluate_dense_on_panel",
    "evaluate_factor",
    "neutralize_factor",
    "validate_expression",
]
