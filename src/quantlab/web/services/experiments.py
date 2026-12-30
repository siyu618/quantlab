"""Experiments service: historical backtest runs (MLflow-like list/compare).

Primary index: ``data/meta.sqlite portfolio_runs`` (read-only) with metrics,
config, hashes and data version; artifacts live under ``artifacts/backtests/<run_id>``.
4 layers are clearly split:
* HISTORICAL_EXPLORATORY — research backtests (2016–2025 explored history)
* HISTORICAL_VALIDATION — reference/reproduction runs (historical validation, never forward evidence)
* REAL_FORWARD — real forward observation ledger / paper accounts (summary only)
* SIMULATED_ACCOUNTS — HISTORICAL_REPLAY simulated paper accounts (summary only)
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantlab.web.config import clean_number
from quantlab.web.serializers.common import (
    envelope,
    paginate,
    sanitize_deep,
    sanitize_text,
    sort_items,
)
from quantlab.web.sqlite_ro import ro_connection

SOURCE = "data/meta.sqlite portfolio_runs + artifacts/backtests (read-only)"

ARTIFACT_FILES = [
    "config.json", "config.yaml", "metrics.json", "metadata.json", "data_quality.json", "summary.md", "report.html",
    "nav.parquet", "daily.parquet", "orders.parquet", "positions.parquet", "trades.parquet", "rejected_orders.parquet", "signals.parquet", "corporate_actions.parquet",
]

VALIDATION_ID_HINTS = ("repro", "frozen_valid", "reference", "baseline", "verify")


def _classify(run_id: str, origin: str) -> str:
    rid = run_id.lower()
    if any(h in rid for h in VALIDATION_ID_HINTS):
        return "HISTORICAL_VALIDATION"
    return "HISTORICAL_EXPLORATORY"


def _load_runs(ctx: Any) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.demo_experiments(ctx)

    def loader() -> dict[str, Any]:
        meta = ctx.mode_ctx.meta_db
        out: dict[str, Any] = {"available": False, "runs": [], "dirs_only": []}
        if meta.exists():
            try:
                with ro_connection(meta, snapshot=True) as con:
                    tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
                    if "portfolio_runs" in tables:
                        rows = [dict(r) for r in con.execute("SELECT * FROM portfolio_runs ORDER BY created_at DESC, run_id").fetchall()]
                        out["available"] = True
                        out["runs"] = rows
            except Exception as exc:  # noqa: BLE001
                out["error"] = f"{type(exc).__name__}: {exc}"
        known = {str(r["run_id"]) for r in out["runs"]}
        bdir = ctx.artifacts_dir / "backtests"
        if bdir.exists():
            base_r = bdir.resolve()
            for d in sorted(bdir.iterdir()):
                if not d.is_dir() or d.name in known or d.name.startswith("backtests_pre_fix"):
                    continue
                try:
                    d.resolve().relative_to(base_r)
                except (OSError, ValueError):
                    continue
                mp = d / "metrics.json"
                cp = d / "config.json"
                if not mp.exists():
                    continue
                try:
                    metrics = json.loads(mp.read_text(encoding="utf-8"))
                    cfg = json.loads(cp.read_text(encoding="utf-8")) if cp.exists() else {}
                except Exception:  # noqa: BLE001
                    continue
                meta_p = d / "metadata.json"
                meta_obj = {}
                if meta_p.exists():
                    try:
                        meta_obj = json.loads(meta_p.read_text(encoding="utf-8"))
                    except Exception:  # noqa: BLE001
                        meta_obj = {}
                out["dirs_only"].append({
                    "run_id": d.name,
                    "created_at": meta_obj.get("generated_at") or meta_obj.get("created_at"),
                    "metrics_json": json.dumps(metrics),
                    "config_json": json.dumps(cfg),
                    "config_hash": meta_obj.get("config_hash"),
                    "input_hash": meta_obj.get("input_hash"),
                    "data_version": meta_obj.get("data_version"),
                    "artifacts_dir": str(d),
                    "report_path": None,
                })
        return out

    return ctx.cached("experiment_runs", {}, loader, ttl=120.0)


def _metrics_summary(metrics: dict[str, Any]) -> dict[str, Any]:
    m = metrics.get("metrics") or {}
    b = metrics.get("benchmark_metrics") or {}
    comp = metrics.get("comparison") or {}
    ew = b.get("equal_weight") or {}
    idx = b.get("index") or {}
    return {
        "cumulative_return": clean_number(m.get("cumulative_return")),
        "annualized_return": clean_number(m.get("annualized_return")),
        "annualized_volatility": clean_number(m.get("annualized_volatility")),
        "sharpe": clean_number(m.get("sharpe")),
        "sortino": clean_number(m.get("sortino")),
        "calmar": clean_number(m.get("calmar")),
        "max_drawdown": clean_number(m.get("max_drawdown")),
        "final_nav": clean_number(m.get("final_nav")),
        "turnover": clean_number(m.get("turnover")),
        "turnover_annualized": clean_number(m.get("turnover_annualized")),
        "trade_count": m.get("trade_count"),
        "order_count": m.get("order_count"),
        "rejected_order_count": m.get("rejected_order_count"),
        "total_costs": clean_number(m.get("total_costs")),
        "avg_position_count": clean_number(m.get("avg_position_count")),
        "avg_cash_weight": clean_number(m.get("avg_cash_weight")),
        "exposure": clean_number(m.get("exposure")),
        "n_days": m.get("n_days"),
        "benchmark_equal_weight_return": clean_number(ew.get("cumulative_return")),
        "benchmark_index_return": clean_number(idx.get("cumulative_return")),
        "excess_vs_equal_weight": clean_number(comp.get("excess_return_vs_equal_weight") if isinstance(comp, dict) else None),
        "excess_vs_index": clean_number(comp.get("excess_return_vs_index") if isinstance(comp, dict) else None),
    }


def _safe_backtest_dir(ctx: Any, run_id: str) -> Path | None:
    """Resolve ``artifacts/backtests/<run_id>`` and require containment under ``artifacts/backtests``."""
    if not run_id or any(ch in run_id for ch in ("/", "\\", "..", "\x00")):
        return None
    try:
        base = (ctx.artifacts_dir / "backtests").resolve()
        cand = (base / run_id).resolve()
        cand.relative_to(base)
    except (OSError, ValueError):
        return None
    return cand


def _contained_file(base: Path | None, *parts: str) -> Path | None:
    if base is None:
        return None
    try:
        base_r = base.resolve()
        cand = (base_r / Path(*parts)).resolve()
        cand.relative_to(base_r)
    except (OSError, ValueError):
        return None
    return cand


def _run_row(raw: dict[str, Any], ctx: Any) -> dict[str, Any]:
    cfg = _safe_dict(raw.get("config_json"))
    metrics = _safe_dict(raw.get("metrics_json"))
    run_id = str(raw.get("run_id"))
    adir = Path(str(raw.get("artifacts_dir") or ""))
    artifact_dir = _safe_backtest_dir(ctx, run_id)
    # never trust an absolute path in the DB; only look under our artifacts dir (resolved containment)
    adir_ok = False
    if adir.exists():
        try:
            adir.resolve().relative_to(ctx.artifacts_dir.resolve())
            adir_ok = True
        except (OSError, ValueError):
            adir_ok = False
    target = artifact_dir if artifact_dir is not None and artifact_dir.exists() else (adir if adir_ok else None)
    present = []
    if isinstance(raw.get("_artifacts"), list):
        present = sanitize_deep(raw.get("_artifacts"))
        target = Path("DEMO") if ctx.mode == "DEMO" else target
    elif target is not None and target.is_dir():
        for name in ARTIFACT_FILES:
            p = target / name
            if p.exists() and p.is_file():
                present.append({"name": name, "size_bytes": p.stat().st_size})
    layer = _classify(run_id, "portfolio_runs")
    return {
        "run_id": run_id,
        "name": run_id,
        "layer": layer,
        "experiment_group": "HISTORICAL",
        "created_at": raw.get("created_at"),
        "data_version": raw.get("data_version"),
        "config_hash": raw.get("config_hash"),
        "input_hash": raw.get("input_hash"),
        "strategy": cfg.get("strategy") or cfg.get("factor"),
        "factor": cfg.get("factor"),
        "top_n": cfg.get("top_n"),
        "rebalance": cfg.get("rebalance") or cfg.get("rebalance_frequency"),
        "start_date": cfg.get("start_date"),
        "end_date": cfg.get("end_date"),
        "benchmark_index": cfg.get("benchmark_index"),
        "cost_model": {
            "commission_rate": clean_number(cfg.get("commission_rate")),
            "slippage_bps": clean_number(cfg.get("slippage_bps")),
            "stamp_duty": cfg.get("stamp_duty") if isinstance(cfg.get("stamp_duty"), (str, int, float, type(None))) else sanitize_deep(cfg.get("stamp_duty")),
            "cost_multiplier": clean_number(cfg.get("cost_multiplier")),
            "execution_schedule": cfg.get("execution_schedule"),
            "fill_model": cfg.get("fill_model"),
        },
        "metrics": sanitize_deep(_metrics_summary(metrics)),
        "n_metrics_keys": len(metrics.get("metrics") or {}),
        "artifacts": present,
        "n_artifacts": len(present),
        "artifacts_available": target is not None or isinstance(raw.get("_artifacts"), list),
        "config": sanitize_deep(cfg),
        "layer_note": "EXPLORATORY historical research (2016–2025 viewed); never forward evidence" if layer == "HISTORICAL_EXPLORATORY" else "Historical reference/reproduction validation run; still historical, never forward evidence",
        "is_forward": False,
    }


def _safe_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value) if value else {}
        return parsed if isinstance(parsed, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _all_rows(ctx: Any) -> list[dict[str, Any]]:
    data = _load_runs(ctx)
    rows = [_run_row(r, ctx) for r in data.get("runs", [])]
    for r in data.get("dirs_only", []):
        rows.append(_run_row(r, ctx))
    return rows


def list_experiments(
    ctx: Any,
    *,
    q: str | None = None,
    layer: str | None = None,
    strategy: str | None = None,
    data_version: str | None = None,
    sort: str = "-created_at",
    limit: int = 30,
    offset: int = 0,
) -> dict[str, Any]:
    rows = _all_rows(ctx)
    items = []
    for r in rows:
        if layer and r["layer"] != layer:
            continue
        if strategy and str(r.get("strategy") or "") != strategy:
            continue
        if data_version and r.get("data_version") != data_version:
            continue
        if q:
            ql = q.lower()
            hay = f"{r['run_id']} {r.get('strategy')} {r.get('factor')} {r.get('data_version')} {r['layer']}".lower()
            if ql not in hay:
                continue
        items.append(r)
    try:
        items = sort_items(items, sort, {"created_at": "created_at", "run_id": "run_id", "cumulative_return": "_m_cum", "sharpe": "_m_sharpe", "max_drawdown": "_m_mdd", "turnover": "_m_turnover", "strategy": "strategy", "data_version": "data_version"}, "-created_at")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    page_items, page = paginate(items, limit, offset)
    groups = {
        "counts": {
            "historical_exploratory": sum(1 for r in rows if r["layer"] == "HISTORICAL_EXPLORATORY"),
            "historical_validation": sum(1 for r in rows if r["layer"] == "HISTORICAL_VALIDATION"),
        },
        "real_forward": {
            "layer": "REAL_FORWARD",
            "description": "Real forward observation ledger & forward paper accounts (read-only). No realized forward returns yet; simulated accounts are NOT forward evidence.",
            "link": "/forward",
            "included_in_backtest_count": False,
        },
        "simulated_accounts": {
            "layer": "SIMULATED_ACCOUNTS",
            "description": "HISTORICAL_REPLAY simulated paper accounts (phase7_60d / phase7_250d), shown on Paper Trading in HISTORICAL_REPLAY mode; never forward evidence.",
            "link": "/paper?mode=HISTORICAL_REPLAY",
            "included_in_backtest_count": False,
        },
    }
    return envelope(ctx, {
        "available": True,
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "layer": layer, "strategy": strategy, "data_version": data_version},
        "sort": sort,
        "groups": groups,
        "facets": {
            "layers": _counts([r["layer"] for r in rows]),
            "strategies": _counts([str(r.get("strategy")) for r in rows if r.get("strategy")]),
            "data_versions": _counts([str(r.get("data_version")) for r in rows if r.get("data_version")]),
        },
        "note": "Historical backtests are exploratory; layers are never merged. Compare warns when windows/definitions differ.",
    }, source=SOURCE)


def _counts(vals: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in vals:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items()))


def _find_row(ctx: Any, run_id: str) -> dict[str, Any] | None:
    return next((r for r in _all_rows(ctx) if r["run_id"] == run_id), None)


def _nav_series(ctx: Any, run_id: str, max_points: int = 300) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo
        return demo.demo_experiment_nav(run_id)
    base_dir = _safe_backtest_dir(ctx, run_id)
    p = _contained_file(base_dir, "nav.parquet")
    if p is None:
        return {"available": False, "points": [], "reason": "invalid run id / path outside backtests dir"}
    if not p.exists():
        return {"available": False, "points": [], "reason": "nav.parquet not present"}
    try:
        import polars as pl

        df = pl.read_parquet(p, columns=["date", "nav", "drawdown", "benchmark_ew_nav", "benchmark_index_nav"])
    except Exception as exc:  # noqa: BLE001
        return {"available": False, "points": [], "reason": f"{type(exc).__name__}"}
    if df.height == 0:
        return {"available": True, "points": [], "n_total": 0}
    first = df["nav"][0]
    ew0 = df["benchmark_ew_nav"][0] if "benchmark_ew_nav" in df.columns else None
    idx0 = df["benchmark_index_nav"][0] if "benchmark_index_nav" in df.columns else None
    n = df.height
    stride = max(1, n // max_points)
    rows = df.to_dicts()
    sampled = rows[::stride]
    if sampled and sampled[-1]["date"] != rows[-1]["date"]:
        sampled.append(rows[-1])
    points = []
    for r in sampled:
        nav = clean_number(r.get("nav"))
        ew = clean_number(r.get("benchmark_ew_nav"))
        idx = clean_number(r.get("benchmark_index_nav"))
        points.append({
            "date": str(r.get("date"))[:10],
            "nav": round(nav / first, 6) if (nav is not None and first) else None,
            "drawdown": clean_number(r.get("drawdown")),
            "benchmark_ew_nav": round(ew / ew0, 6) if (ew is not None and ew0) else None,
            "benchmark_index_nav": round(idx / idx0, 6) if (idx is not None and idx0) else None,
        })
    return {"available": True, "points": points, "n_total": n, "start_date": str(rows[0]["date"])[:10], "end_date": str(rows[-1]["date"])[:10], "first_day_nav": clean_number(first), "normalization": "each series normalized to its first day = 1.0"}


def get_experiment(ctx: Any, run_id: str) -> dict[str, Any] | None:
    row = _find_row(ctx, run_id)
    if row is None:
        return None
    raw = next((r for r in _load_runs(ctx).get("runs", []) if str(r.get("run_id")) == run_id), None)
    metrics_full = _safe_dict((raw or {}).get("metrics_json"))
    artifact_dir = _safe_backtest_dir(ctx, run_id)
    data_quality = None
    dq_path = _contained_file(artifact_dir, "data_quality.json")
    if dq_path is not None and dq_path.exists():
        try:
            data_quality = sanitize_deep(json.loads(dq_path.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            data_quality = None
    summary_md = None
    sp = _contained_file(artifact_dir, "summary.md")
    if sp is not None and sp.exists():
        try:
            summary_md = sanitize_text(sp.read_text(encoding="utf-8"), max_len=12000)
        except Exception:  # noqa: BLE001
            summary_md = None
    nav = _nav_series(ctx, run_id)
    return envelope(ctx, {
        "available": True,
        "experiment": row,
        "metrics_full": sanitize_deep({
            "strategy": metrics_full.get("metrics") or {},
            "benchmark_metrics": metrics_full.get("benchmark_metrics") or {},
            "comparison": metrics_full.get("comparison") or {},
            "monthly_returns": metrics_full.get("monthly_returns") or {},
            "yearly_returns": metrics_full.get("yearly_returns") or {},
            "sample_metrics": metrics_full.get("sample_metrics") or {},
        }),
        "nav": nav,
        "data_quality": data_quality,
        "summary_markdown": summary_md,
    }, source=SOURCE, as_of=row.get("end_date"))


def compare_experiments(ctx: Any, ids: list[str], *, max_ids: int = 6) -> dict[str, Any]:
    clean: list[str] = []
    for i in ids:
        if i and i not in clean:
            clean.append(i)
    if len(clean) < 2:
        raise ValueError("compare requires at least 2 run ids")
    if len(clean) > max_ids:
        raise ValueError(f"compare supports at most {max_ids} runs")
    rows = []
    missing = []
    for rid in clean:
        r = _find_row(ctx, rid)
        if r is None:
            missing.append(rid)
        else:
            rows.append(r)
    if missing:
        raise ValueError(f"unknown run id(s): {missing}")
    # parameter diff
    config_keys = sorted({k for r in rows for k in (r.get("config") or {})})
    param_all = []
    for k in config_keys:
        vals = [(r.get("config") or {}).get(k) for r in rows]
        distinct = {json.dumps(v, sort_keys=True, default=str) for v in vals}
        param_all.append({
            "key": k,
            "values": {r["run_id"]: sanitize_deep((r.get("config") or {}).get(k)) for r in rows},
            "differs": len(distinct) > 1,
        })
    param_diff = [p for p in param_all if p["differs"]]
    metric_keys = ["cumulative_return", "annualized_return", "annualized_volatility", "sharpe", "max_drawdown", "final_nav", "turnover", "turnover_annualized", "trade_count", "total_costs", "avg_position_count", "avg_cash_weight", "benchmark_equal_weight_return", "benchmark_index_return"]
    metric_diff = [{"metric": k, "values": {r["run_id"]: (r.get("metrics") or {}).get(k) for r in rows}} for k in metric_keys]
    windows = {r["run_id"]: {"start_date": r.get("start_date"), "end_date": r.get("end_date")} for r in rows}
    definitions = {r["run_id"]: {"strategy": r.get("strategy"), "factor": r.get("factor"), "top_n": r.get("top_n"), "data_version": r.get("data_version"), "cost_model": r.get("cost_model")} for r in rows}
    warnings = []
    if len({(w["start_date"], w["end_date"]) for w in windows.values()}) > 1:
        warnings.append("Time windows differ across runs — returns/metrics are NOT directly comparable.")
    if len({d["data_version"] for d in definitions.values()}) > 1:
        warnings.append("Data versions differ across runs — results are NOT directly comparable.")
    if len({d["strategy"] for d in definitions.values()}) > 1 or len({d["factor"] for d in definitions.values()}) > 1:
        warnings.append("Strategy/factor definitions differ across runs — compare metrics with caution.")
    if len({json.dumps(d["cost_model"], sort_keys=True) for d in definitions.values()}) > 1:
        warnings.append("Cost model differs across runs — net returns are NOT directly comparable.")
    if len({d["top_n"] for d in definitions.values()}) > 1:
        warnings.append("Top-N selection size differs across runs.")
    navs = {}
    for rid in clean:
        series = _nav_series(ctx, rid, max_points=250)
        navs[rid] = series
    layers = {r["run_id"]: r["layer"] for r in rows}
    if len(set(layers.values())) > 1:
        warnings.append("Runs span different experiment layers (exploratory vs validation).")
    return envelope(ctx, {
        "available": True,
        "ids": clean,
        "runs": rows,
        "comparable": len(warnings) == 0,
        "warnings": warnings,
        "parameter_diff": param_diff,
        "parameter_all": param_all,
        "metric_diff": metric_diff,
        "window_diff": {"windows": windows, "same_window": len({(w["start_date"], w["end_date"]) for w in windows.values()}) == 1},
        "definition_diff": {"definitions": definitions, "layers": layers, "same_strategy": len({d["strategy"] for d in definitions.values()}) == 1, "same_data_version": len({d["data_version"] for d in definitions.values()}) == 1},
        "artifacts": {r["run_id"]: {"available": r["artifacts_available"], "files": r["artifacts"]} for r in rows},
        "nav": navs,
        "layer": "HISTORICAL_EXPLORATORY / HISTORICAL_VALIDATION",
        "note": "Historical backtests only. Never present as forward evidence or simulated paper account returns.",
    }, source=SOURCE)


__all__ = ["SOURCE", "list_experiments", "get_experiment", "compare_experiments"]
