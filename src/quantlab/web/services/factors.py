"""Alpha library / factor research service (read-only registries + artifacts).

Real registered factors come from ``quantlab.factors.registry.list_all_factors``
(64 built-ins) merged with 2016–2025 exploratory research artifacts:
``research/phase3_5/factor_metrics.parquet`` (all 64), ``factor_screening.json``
(correlation + screening notes), ``factor_correlation.parquet`` and
``research/res_factor_library_2016_2025/{factor_summary.json,library_summary.parquet}``
(39 factors with quantile/decay/IC detail).  Phase 6 alpha candidates come from
``research/phase6/phase6.sqlite``; records without an explicit
``primary_signal_id`` are reported as PENDING_CONFIRMATION (never defaulting to
the first Rank IC metric).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from quantlab.web.config import clean_number
from quantlab.web.serializers.common import (
    envelope,
    page_meta,
    paginate,
    sanitize_deep,
    sanitize_text,
    sort_items,
)
from quantlab.web.sqlite_ro import ro_connection

SOURCE = "factor registry + research/phase3_5 + research/res_factor_library_2016_2025 (read-only)"

# Chinese search hints -> canonical factor keywords (UI language assistance only;
# factor identities/names remain canonical English registry ids).
FACTOR_ZH_SEARCH_ALIASES: dict[str, list[str]] = {
    "反转": ["reversal"], "动量": ["momentum"], "波动": ["volatility", "vol"], "非流动性": ["amihud", "illiquidity"],
    "流动性": ["amihud", "illiquidity", "amount", "turnover", "volume"], "换手": ["turnover"], "成交": ["amount", "volume"],
    "成交量": ["volume", "amount"], "量比": ["volume"], "市值": ["market_cap", "size"], "规模": ["size", "market_cap"],
    "均线": ["ma", "price"], "布林": ["bollinger"], "隔夜": ["overnight"], "超买": ["rsi"], "超卖": ["rsi"],
    "偏度": ["skew"], "峰度": ["kurtosis"], "最大": ["max"], "回撤": ["drawdown"], "相关性": ["corr"],
    "贝塔": ["beta"], "残差": ["residual"], "日内": ["intraday"], "振幅": ["range"], "收益": ["return"], "价格": ["price"],
}

ALPHA_SOURCE = "research/phase6/phase6.sqlite alpha library (read-only, EXPLORATORY)"

FAMILY_ORDER = ["Liquidity", "Momentum", "Reversal", "Volatility", "Size", "Volume", "Price-Volume", "Technical", "Share Structure", "Price", "Risk Filter"]

FACTOR_PAPER_HINTS = {
    "reversal": ["jegadeesh_1990"],
    "momentum": ["jegadeesh_titman_1993"],
    "amihud": ["amihud_2002", "amihud_2019_revisit"],
    "volatility": ["ang_hodrick_xing_zhang_2006"],
    "max": ["bali_cakici_whitelaw_2011"],
    "lottery": ["bali_cakici_whitelaw_2011"],
}


def _json_load(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _load_bundle(ctx: Any) -> dict[str, Any]:
    """Load and cache factor metadata/metrics for this workspace."""
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.factor_bundle()

    def loader() -> dict[str, Any]:
        from quantlab.factors.registry import list_all_factors

        registry = list_all_factors()
        arts = ctx.artifacts_dir
        metrics: dict[str, dict[str, Any]] = {}
        metrics_dv = None
        try:
            import polars as pl

            fm = arts / "research" / "phase3_5" / "factor_metrics.parquet"
            if fm.exists():
                for r in pl.read_parquet(fm).iter_rows(named=True):
                    metrics[str(r.get("factor"))] = r
            corr_path = arts / "research" / "phase3_5" / "factor_correlation.parquet"
            corr_matrix: dict[str, dict[str, float | None]] = {}
            if corr_path.exists():
                cdf = pl.read_parquet(corr_path)
                for r in cdf.iter_rows(named=True):
                    key = str(r.get("factor"))
                    corr_matrix[key] = {k: clean_number(v) for k, v in r.items() if k != "factor"}
            lib_path = arts / "research" / "res_factor_library_2016_2025" / "library_summary.parquet"
            library: dict[str, dict[str, Any]] = {}
            if lib_path.exists():
                for r in pl.read_parquet(lib_path).iter_rows(named=True):
                    library[str(r.get("factor_id"))] = r
        except Exception:  # noqa: BLE001
            corr_matrix, library = {}, {}
        screen = _json_load(arts / "research" / "phase3_5" / "factor_screening.json") or {}
        metrics_dv = screen.get("data_version") or metrics_dv
        lib_summary = _json_load(arts / "research" / "res_factor_library_2016_2025" / "factor_summary.json") or {}
        detailed = lib_summary.get("factors") or {}
        return {
            "registry": registry,
            "metrics": metrics,
            "corr_matrix": corr_matrix,
            "library": library,
            "screen": screen,
            "detailed": detailed,
            "research_data_version": metrics_dv,
            "screening_notes": screen.get("notes") or [],
            "bias_audit": screen.get("bias_audit") or {},
        }

    return ctx.cached("factor_bundle", {}, loader, ttl=120.0)


def _max_corr(corr_matrix: dict[str, dict[str, float | None]], fid: str, top: int = 5) -> tuple[float | None, list[dict[str, Any]]]:
    row = corr_matrix.get(fid) or {}
    pairs = []
    for other, v in row.items():
        if other == fid or v is None:
            continue
        pairs.append({"factor_id": other, "corr": v})
    pairs.sort(key=lambda x: -abs(x["corr"]))
    return (abs(pairs[0]["corr"]) if pairs else None), pairs[:top]


def _lifecycle(metric: dict[str, Any] | None, registry_item: dict[str, Any]) -> str:
    if not metric:
        return "REGISTERED_NOT_RESEARCHED"
    if metric.get("severely_biased"):
        return "BARRED_BIAS_AUDIT"
    status = str(metric.get("status") or "").lower()
    if status == "invalid":
        return "INVALID_SCREENING"
    if status == "warning":
        return "RESEARCHED_WITH_WARNINGS"
    if status == "valid":
        return "RESEARCHED_EXPLORATORY"
    return "REGISTERED"


def _screen_primary_metric(metric: dict[str, Any] | None) -> dict[str, Any]:
    if not metric:
        return {"status": "PENDING_CONFIRMATION", "horizon": None, "note": "No screening metrics available; primary metric pending confirmation."}
    horizon = 5
    return {
        "status": "SCREENING_PRIMARY_HORIZON",
        "horizon": horizon,
        "metric": "rank_ic_5d",
        "note": "Primary horizon 5d is the pre-configured research screening primary_horizon (factor_summary config); not selected by web UI.",
    }


CATEGORY_FAMILY = {
    "liquidity": "Liquidity", "market_cap": "Size", "momentum_reversal": "Momentum",
    "price": "Price", "price_volume": "Price-Volume", "risk": "Risk Filter",
    "share_structure": "Share Structure", "technical": "Technical", "volatility": "Volatility", "volume": "Volume",
}


def _factor_row(fid: str, reg: dict[str, Any], bundle: dict[str, Any]) -> dict[str, Any]:
    metric = bundle["metrics"].get(fid)
    lib = bundle["library"].get(fid)
    detailed = fid in bundle["detailed"]
    max_corr, top_corr = _max_corr(bundle["corr_matrix"], fid)
    quality: dict[str, Any] = {
        "bias_audit_overall": metric.get("bias_audit_overall") if metric else None,
        "screening_status": metric.get("status") if metric else None,
        "eligible_for_formal_alpha": metric.get("eligible_for_formal_alpha") if metric else None,
        "barred_reasons": list(metric.get("barred_reasons") or []) if metric else [],
        "failed_checks": [k for k, v in (metric.get("bias_checks") or {}).items() if v == "FAIL"] if metric else [],
        "warning_checks": [k for k, v in (metric.get("bias_checks") or {}).items() if v == "WARNING"] if metric else [],
        "severely_biased": metric.get("severely_biased") if metric else None,
        "reasons": list(metric.get("reasons") or []) if metric else [],
    }
    row = {
        "factor_id": fid,
        "name": reg.get("display_name") or reg.get("name") or fid,
        "display_name": reg.get("display_name") or reg.get("name"),
        "identifier": reg.get("name"),
        "family": (metric or {}).get("family") or CATEGORY_FAMILY.get(str(reg.get("category") or ""), reg.get("category") or "Uncategorized"),
        "category": reg.get("category"),
        "expression": reg.get("formula"),
        "formula": reg.get("formula"),
        "description": sanitize_text(reg.get("description"), max_len=1000),
        "rationale": sanitize_text(reg.get("hypothesis"), max_len=1200),
        "research_source": reg.get("source"),
        "author": reg.get("author"),
        "version": reg.get("version"),
        "implementation_hash": reg.get("implementation_hash") or (metric or {}).get("implementation_hash"),
        "direction": reg.get("direction"),
        "frequency": reg.get("frequency"),
        "lookback": reg.get("lookback"),
        "min_observations": reg.get("min_observations"),
        "parameters": sanitize_deep(reg.get("parameters") or {}),
        "required_fields": list(reg.get("required_fields") or []),
        "data_availability": reg.get("data_availability") or (metric or {}).get("data_availability"),
        "rank_ic": clean_number((metric or {}).get("rank_ic_5d")),
        "icir": clean_number((metric or {}).get("rank_icir_5d")),
        "hac_t": clean_number((metric or {}).get("rank_ic_hac_t")),
        "hac_p": clean_number((metric or {}).get("rank_ic_hac_p")),
        "q_value_bh": clean_number((metric or {}).get("q_value_bh_5d")),
        "coverage": clean_number((metric or {}).get("coverage")),
        "turnover": clean_number((metric or {}).get("top_decile_turnover_weekly")),
        "turnover_annualized": clean_number((lib or {}).get("annualized_turnover") or (metric or {}).get("top_decile_turnover_weekly")),
        "correlation": max_corr,
        "top_correlations": top_corr,
        "forward_performance": {
            "status": "NOT_FORWARD_VALIDATED",
            "true_prospective_records": 0,
            "note": "No per-factor true prospective forward validation records; 2016–2025 results are exploratory only.",
        },
        "quality_gate": quality,
        "lifecycle": _lifecycle(metric, reg),
        "primary_metric_selection": _screen_primary_metric(metric),
        "metrics_available": metric is not None,
        "detail_available": detailed,
        "research_layer": "EXPLORATORY_2016_2025",
            "research_data_version": bundle.get("research_data_version"),
        "enabled": reg.get("enabled"),
    }
    return row


def list_factors(
    ctx: Any,
    *,
    q: str | None = None,
    family: str | None = None,
    lifecycle: str | None = None,
    quality: str | None = None,
    sort: str = "factor_id",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    bundle = _load_bundle(ctx)
    rows = [_factor_row(str(reg.get("factor_id")), reg, bundle) for reg in bundle["registry"]]
    # Phase 8.4.2: custom research factor assets (read-only scan of artifacts/research/*/factors)
    builtin_ids = {str(r["factor_id"]) for r in rows}
    seen_custom: set[str] = set()
    for asset in reversed(_load_custom_assets(ctx)):
        fid = str(asset.get("factor_id"))
        if fid in builtin_ids or fid in seen_custom:
            continue
        seen_custom.add(fid)
        rows.append(_custom_factor_row(asset, ctx))
    families: dict[str, int] = {}
    for r in rows:
        families[str(r["family"])] = families.get(str(r["family"]), 0) + 1
    items = []
    for r in rows:
        if family and r["family"] != family:
            continue
        if lifecycle and r["lifecycle"] != lifecycle:
            continue
        if quality:
            ql = quality.lower()
            overall = str((r["quality_gate"] or {}).get("bias_audit_overall") or "").lower()
            status = str((r["quality_gate"] or {}).get("screening_status") or "").lower()
            if ql not in (overall, status):
                continue
        if q:
            ql = q.lower()
            name_l = str(r['name'] or '').lower()
            fid_l = str(r['factor_id'] or '').lower()
            expr_l = str(r['expression'] or '').lower()
            rat_l = str(r['rationale'] or '').lower()
            desc_l = str(r['description'] or '').lower()
            fam_l = str(r['family'] or '').lower()
            hay = f"{fid_l} {name_l} {fam_l} {expr_l} {rat_l} {desc_l}"
            mapped = [en for zh_kw, en_list in FACTOR_ZH_SEARCH_ALIASES.items() if zh_kw in q for en in en_list]
            if ql in name_l:
                rank = 0
            elif ql in fid_l or (mapped and any(en in fid_l or en in name_l for en in mapped)):
                rank = 1
            elif mapped and any(en in hay for en in mapped):
                rank = 2
            elif ql in hay:
                rank = 3
            else:
                continue
        else:
            rank = 0
        r = dict(r)
        r["_search_boost"] = rank
        items.append(r)
    if not items and q:
        # fallback: multi-token queries (e.g. "低波 low volatility") match any token/alias
        import re as _re
        tokens = [tok for tok in _re.split(r"[\s,，/]+", str(q).lower()) if tok]
        mapped_tokens: list[str] = []
        for tok in tokens:
            mapped_tokens.append(tok)
            for zh_kw, en_list in FACTOR_ZH_SEARCH_ALIASES.items():
                if tok in zh_kw or zh_kw in tok:
                    mapped_tokens.extend(en_list)
        for r0 in rows:
            if family and r0["family"] != family:
                continue
            if lifecycle and r0["lifecycle"] != lifecycle:
                continue
            if quality:
                ql = quality.lower()
                overall = str((r0["quality_gate"] or {}).get("bias_audit_overall") or "").lower()
                status = str((r0["quality_gate"] or {}).get("screening_status") or "").lower()
                if ql not in (overall, status):
                    continue
            hay = " ".join(str(r0.get(k) or "").lower() for k in ("factor_id", "name", "family", "expression", "rationale", "description"))
            if any(tok and tok in hay for tok in mapped_tokens):
                rr = dict(r0)
                rr["_search_boost"] = 4
                items.append(rr)
    try:
        items = sort_items(items, sort, {
            "factor_id": "factor_id", "name": "name", "family": "family", "rank_ic": "rank_ic",
            "icir": "icir", "hac_t": "hac_t", "coverage": "coverage", "turnover": "turnover",
            "correlation": "correlation", "lifecycle": "lifecycle",
        }, "factor_id")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    if q:
        items.sort(key=lambda r: (int(r.get("_search_boost") or 0), str(r.get("factor_id"))))
    for r in items:
        r.pop("_search_boost", None)
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {
        "available": True,
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "family": family, "lifecycle": lifecycle, "quality": quality},
        "sort": sort,
        "facets": {
            "families": [{"family": k, "count": v} for k, v in sorted(families.items(), key=lambda kv: (FAMILY_ORDER.index(kv[0]) if kv[0] in FAMILY_ORDER else 99, kv[0]))],
            "lifecycles": _counts([str(r["lifecycle"]) for r in rows]),
        },
        "summary": {
            "n_registered": len(rows),
            "n_with_research_metrics": sum(1 for r in rows if r["metrics_available"]),
            "n_with_detail": sum(1 for r in rows if r["detail_available"]),
            "n_forward_validated": 0,
            "research_data_version": bundle.get("research_data_version"),
        },
        "notes": bundle.get("screening_notes") or [],
        "layer": "RESEARCH_EXPLORATORY",
    }, source=SOURCE)


def _counts(values: list[str]) -> dict[str, int]:
    out: dict[str, int] = {}
    for v in values:
        out[v] = out.get(v, 0) + 1
    return dict(sorted(out.items()))


def get_factor(ctx: Any, factor_id: str) -> dict[str, Any] | None:
    bundle = _load_bundle(ctx)
    reg = next((r for r in bundle["registry"] if str(r.get("factor_id")) == factor_id), None)
    if reg is None:
        asset = next((a for a in reversed(_load_custom_assets(ctx)) if str(a.get("factor_id")) == factor_id), None)
        if asset is None:
            return None
        return _custom_factor_detail(ctx, asset)
    row = _factor_row(factor_id, reg, bundle)
    metric = bundle["metrics"].get(factor_id) or {}
    detail = bundle["detailed"].get(factor_id) or {}
    corr_matrix = bundle["corr_matrix"]
    corr_row = corr_matrix.get(factor_id) or {}
    corr_pairs = sorted(
        [{"factor_id": k, "corr": v} for k, v in corr_row.items() if k != factor_id and v is not None],
        key=lambda x: -abs(x["corr"]),
    )
    # IC history: yearly real values from metrics + monthly real series for detailed factors
    yearly = metric.get("yearly_rank_ic") or {}
    ic_yearly = [{"year": str(y), "rank_ic": clean_number(v)} for y, v in sorted(yearly.items())]
    monthly_series: list[dict[str, Any]] = []
    ic_by_horizon: list[dict[str, Any]] = []
    quantile_groups: list[dict[str, Any]] = []
    decay_horizons: list[dict[str, Any]] = []
    if detail:
        by_h = ((detail.get("ic") or {}).get("by_horizon") or {})
        for _hkey, hval in sorted(by_h.items(), key=lambda kv: int(str(kv[0])[1:]) if str(kv[0])[1:].isdigit() else 999):
            if not isinstance(hval, dict):
                continue
            rk = hval.get("rank_ic") or {}
            ic_by_horizon.append({
                "horizon": hval.get("horizon"),
                "rank_ic_mean": clean_number(rk.get("mean")),
                "ic_mean": clean_number((hval.get("ic") or {}).get("mean")),
                "t_stat": clean_number(rk.get("t_stat")),
                "n_dates": rk.get("n_dates"),
                "positive_pct": clean_number(rk.get("positive_pct")),
            })
            if hval.get("horizon") == 5 and isinstance(rk.get("monthly_mean"), dict):
                monthly_series = [{"month": str(m), "rank_ic": clean_number(v)} for m, v in sorted(rk["monthly_mean"].items())]
        for key in ("h5_g10", "h5_g5"):
            q = (detail.get("quantile") or {}).get(key)
            if q:
                groups = []
                for g in (q.get("groups") or []):
                    if isinstance(g, dict):
                        gnum = g.get("quantile")
                        if gnum is None:
                            gnum = g.get("group")
                    else:
                        gnum = None
                    groups.append({
                        "group": gnum,
                        "label": f"Q{gnum}" if gnum is not None else None,
                        "mean_forward_return": clean_number(g.get("mean_forward_return")) if isinstance(g, dict) else None,
                        "win_rate": clean_number(g.get("win_rate")) if isinstance(g, dict) else None,
                        "turnover": clean_number(g.get("turnover")) if isinstance(g, dict) else None,
                        "n_dates": g.get("n_dates") if isinstance(g, dict) else None,
                    })
                q_n = len(groups) if q.get("n_groups") is None else q.get("n_groups")
                quantile_groups.append({
                    "key": key,
                    "n_groups": q_n,
                    "horizon": q.get("horizon"),
                    "monotonicity": clean_number(q.get("monotonicity")),
                    "top_minus_bottom": clean_number(q.get("top_minus_bottom")),
                    "long_only_top": sanitize_deep(q.get("long_only_top")),
                    "universe_mean_forward_return": clean_number(q.get("universe_mean_forward_return")),
                    "groups": groups,
                })
        decay = detail.get("decay") or {}
        for h in (decay.get("horizons") or []):
            if isinstance(h, dict):
                decay_horizons.append({
                    "horizon": h.get("horizon"),
                    "rank_ic_mean": clean_number(h.get("rank_ic_mean") or (h.get("rank_ic") or {}).get("mean") if isinstance(h.get("rank_ic"), dict) else h.get("rank_ic_mean")),
                    "ic_mean": clean_number(h.get("ic_mean")),
                    "spread_top_minus_bottom": clean_number(h.get("spread_top_minus_bottom")),
                    "turnover_one_way": clean_number(h.get("turnover_one_way")),
                    "annualized_cost_drag": clean_number(h.get("annualized_cost_drag")),
                })
    turnover_detail = detail.get("turnover") if detail else None
    papers = []
    for hint, paper_ids in FACTOR_PAPER_HINTS.items():
        if hint in factor_id:
            papers.extend(paper_ids)
    papers = sorted(set(papers))
    linked_alphas = _alphas_for_factor(ctx, factor_id)
    sections = {
        "definition": {
            "name": row["name"], "identifier": row["identifier"], "description": row["description"],
            "formula": row["formula"], "parameters": row["parameters"], "direction": row["direction"],
            "frequency": row["frequency"], "lookback": row["lookback"], "min_observations": row["min_observations"],
            "version": row["version"], "implementation_hash": row["implementation_hash"],
            "data_availability": row["data_availability"], "research_layer": row["research_layer"],
        },
        "source_paper": {
            "paper_ids": papers,
            "research_source": row["research_source"],
            "author": row["author"],
            "note": "Linked paper registry entries by factor family theme; see Papers page for original vs QuantLab results (never conflated).",
        },
        "dependencies": {"required_fields": row["required_fields"], "lookback": row["lookback"], "min_observations": row["min_observations"]},
        "expression": {"formula": row["formula"], "parameters": row["parameters"], "implementation_hash": row["implementation_hash"]},
        "research_history": {
            "available": bool(metric) or bool(detail),
            "screening_data_version": bundle.get("research_data_version"),
            "layer": "EXPLORATORY_2016_2025 (already viewed; not confirmatory)",
            "screening_factors": bundle.get("screen", {}).get("n_factors_registered"),
            "notes": bundle.get("screening_notes") or [],
        },
        "ic_series": {"available": bool(ic_yearly), "granularity": "yearly", "series": ic_yearly, "monthly_series": monthly_series, "monthly_granularity_note": "monthly Rank IC at 5d horizon" if monthly_series else "monthly series not available for this factor"},
        "rolling_ic": {"available": False, "series": [], "reason": "No persisted per-factor rolling IC series artifact; yearly IC and monthly mean IC shown instead."},
        "quantile_returns": {"available": bool(quantile_groups), "groups": quantile_groups, "metric_quintile_mean_forward_returns_5d": sanitize_deep(metric.get("quintile_mean_forward_returns_5d")), "note": "Exploratory long-only 5d forward returns; overlapping-horizon warning applies." if quantile_groups else "Detailed quantile table not available for this factor (not in 39-factor detailed library)."},
        "monotonicity": {"available": metric.get("monotonicity") is not None, "monotonicity": clean_number(metric.get("monotonicity")), "yearly_sign_consistency": clean_number(metric.get("yearly_sign_consistency")), "top_minus_bottom_5d": clean_number(metric.get("top_minus_bottom_5d"))},
        "style_exposure": {"available": bool(metric.get("style_rank_corr")), "style_rank_corr": sanitize_deep(metric.get("style_rank_corr") or {}), "industry_rank_r2": clean_number(metric.get("industry_rank_r2")), "note": "Market-cap/industry neutralisation exposures are UNAVAILABLE (no historical PIT exposures); never backfilled."},
        "cost_sensitivity": {"available": metric.get("estimated_roundtrip_cost_bps") is not None or bool(turnover_detail), "estimated_roundtrip_cost_bps": clean_number(metric.get("estimated_roundtrip_cost_bps")), "top_decile_turnover_weekly": clean_number(metric.get("top_decile_turnover_weekly")), "bottom_decile_turnover_weekly": clean_number(metric.get("bottom_decile_turnover_weekly")), "turnover": sanitize_deep(turnover_detail), "annualized_cost_drag": clean_number((bundle["library"].get(factor_id) or {}).get("annualized_cost_drag")), "note": "Model-conditional cost sensitivity; not calibrated market impact capacity."},
        "correlation": {"available": bool(corr_pairs), "top_correlations": corr_pairs[:10], "high_corr_pairs": sanitize_deep(metric.get("high_corr_pairs") or []), "opposite_equivalent_pairs": sanitize_deep(metric.get("opposite_equivalent_pairs") or []), "note": "Weekly cross-sectional signal correlation over 2016–2025."},
        "independent_predictive": {"incremental_ic_approx": clean_number(metric.get("incremental_ic_approx")), "q_value_bh_5d": clean_number(metric.get("q_value_bh_5d")), "hac_t": row["hac_t"], "same_formula_window_group": sanitize_deep(metric.get("same_formula_window_group") or []), "note": "Approximate incremental IC is derived from correlation matrix and IC vector; not a causal orthogonal Alpha."},
        "forward_validation": {"status": "NOT_FORWARD_VALIDATED", "true_prospective_records": 0, "note": "No true prospective forward validation for this factor; historical exploration never counts as forward evidence.", "forward_ledger_page": "/forward"},
        "limitations": {
            "reasons": sanitize_deep(metric.get("reasons") or []),
            "barred_reasons": sanitize_deep(metric.get("barred_reasons") or []),
            "bias_checks": sanitize_deep(metric.get("bias_checks") or {}),
            "severely_biased": metric.get("severely_biased"),
            "notes": [
                "2016–2025 data has been viewed in earlier phases: results are EXPLORATORY, not confirmatory.",
                "No PIT market-cap/industry exposures: neutralisation unavailable.",
                "ST history partial (SZ covered; SH/BJ unknown).",
                "Sample overlap: IC inference uses HAC / non-overlap / block bootstrap; overlapping horizons are not independent.",
            ] + ([str(x) for x in (detail.get("decay") or {}).get("warning", [])] if isinstance((detail.get("decay") or {}).get("warning"), list) else []),
        },
        "linked": {"alphas": linked_alphas, "studies": [], "experiments": _linked_experiments(bundle, factor_id), "papers": papers},
    }
    return envelope(ctx, {"available": True, "factor": row, "sections": sections, "metrics": sanitize_deep(metric)}, source=SOURCE, as_of=None)


def _linked_experiments(bundle: dict[str, Any], factor_id: str) -> list[dict[str, Any]]:
    return []


def _alphas_for_factor(ctx: Any, factor_id: str) -> list[dict[str, Any]]:
    if ctx.mode == "DEMO":
        return []
    path = ctx.artifacts_dir / "research" / "phase6" / "phase6.sqlite"
    if not path.exists():
        return []
    try:
        with ro_connection(path, snapshot=True) as con:
            rows = con.execute("SELECT alpha_id, version, status, payload_json FROM alphas ORDER BY alpha_id, version").fetchall()
    except Exception:  # noqa: BLE001
        return []
    latest: dict[str, dict[str, Any]] = {}
    for r in rows:
        latest[str(r["alpha_id"])] = {"alpha_id": r["alpha_id"], "version": r["version"], "status": r["status"], "payload": _safe_json(r["payload_json"])}
    out = []
    for a in latest.values():
        payload = a["payload"]
        related = payload.get("related_factors") or payload.get("factors") or []
        text = " ".join(str(x) for x in related) + " " + str(payload.get("factor_expression") or "") + " " + str(payload.get("name") or "")
        if factor_id in text:
            out.append({"alpha_id": a["alpha_id"], "status": a["status"], "family": payload.get("family"), "primary_metric_status": _alpha_primary(payload)["status"]})
    return out


def _safe_json(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def _alpha_primary(payload: dict[str, Any]) -> dict[str, Any]:
    """Primary metric selection: never default to the first Rank IC metric."""
    sel = payload.get("primary_metric_selection")
    psid = payload.get("primary_signal_id") or payload.get("primary_factor_id")
    if isinstance(sel, dict) and sel.get("status") and sel.get("status") != "REQUIRES_EXPLICIT_SELECTION" and sel.get("status") != "PENDING_CONFIRMATION":
        return {"status": "CONFIRMED", "primary_signal_id": psid or sel.get("primary_signal_id"), "primary_factor_id": sel.get("primary_factor_id"), "primary_metric": sel.get("primary_metric"), "primary_horizon": sel.get("primary_horizon"), "reason": sel.get("reason"), "selection": sel}
    if psid:
        return {"status": "CONFIRMED", "primary_signal_id": psid, "primary_factor_id": payload.get("primary_factor_id") or psid, "primary_metric": payload.get("primary_metric"), "primary_horizon": payload.get("primary_horizon") or payload.get("primary_horizon_days"), "reason": "explicit primary_signal_id/primary_factor_id", "selection": sel}
    return {
        "status": "PENDING_CONFIRMATION",
        "primary_signal_id": None,
        "primary_factor_id": None,
        "primary_metric": None,
        "primary_horizon": None,
        "reason": "no explicit primary_signal_id/primary_factor_id recorded; primary metric pending confirmation (never defaults to the first Rank IC metric)",
        "selection": sel if isinstance(sel, dict) else None,
    }


def list_alphas(
    ctx: Any,
    *,
    q: str | None = None,
    status: str | None = None,
    family: str | None = None,
    sort: str = "alpha_id",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    if ctx.mode == "DEMO":
        from quantlab.web.services import demo

        return demo.list_alphas(ctx, q=q, status=status, family=family, sort=sort, limit=limit, offset=offset)
    path = ctx.artifacts_dir / "research" / "phase6" / "phase6.sqlite"
    if not path.exists():
        return envelope(ctx, {"available": False, "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "filters": {}}, source=ALPHA_SOURCE)
    try:
        with ro_connection(path, snapshot=True) as con:
            raw = [dict(r) for r in con.execute("SELECT alpha_id, version, payload_json, status, created_at, updated_at FROM alphas ORDER BY alpha_id, version").fetchall()]
            events = [dict(r) for r in con.execute("SELECT alpha_id, version, ts, event, from_status, to_status, detail_json FROM alpha_events ORDER BY ts DESC").fetchall()]
    except Exception as exc:  # noqa: BLE001
        return envelope(ctx, {"available": False, "error": f"{type(exc).__name__}", "items": [], "n_items": 0, "total": 0, "page": page_meta(0, limit, offset), "filters": {}}, source=ALPHA_SOURCE)
    latest: dict[str, dict[str, Any]] = {}
    for r in raw:
        latest[str(r["alpha_id"])] = r
    events_by: dict[str, list[dict[str, Any]]] = {}
    for e in events:
        events_by.setdefault(str(e["alpha_id"]), []).append(e)
    items = []
    for aid, r in sorted(latest.items()):
        payload = _safe_json(r["payload_json"])
        primary = _alpha_primary(payload)
        fe = payload.get("forward_observation") or {}
        qg = payload.get("quality_gate") or {}
        row = {
            "alpha_id": aid,
            "version": r["version"],
            "name": sanitize_text(payload.get("name") or aid, max_len=200),
            "family": payload.get("family"),
            "status": r["status"],
            "lifecycle": r["status"],
            "created_at": r["created_at"],
            "updated_at": r["updated_at"],
            "primary_signal_id": primary["primary_signal_id"],
            "primary_metric_selection": primary,
            "primary_metric_status": primary["status"],
            "rank_ic": clean_number(payload.get("RankIC")),
            "ic": clean_number(payload.get("IC")),
            "icir": clean_number(payload.get("ICIR")),
            "hac_t": clean_number(payload.get("HAC_t")),
            "annual_return": clean_number(payload.get("annual_return")),
            "sharpe": clean_number(payload.get("Sharpe")),
            "max_drawdown": clean_number(payload.get("drawdown")),
            "turnover": clean_number(payload.get("turnover")),
            "cost": clean_number(payload.get("cost")),
            "quality_gate": {"overall_status": qg.get("overall_status"), "failed_checks": qg.get("failed_checks"), "inconclusive_checks": qg.get("inconclusive_checks")},
            "forward_validation": {"status": fe.get("status") or "NOT_VALIDATED", "true_prospective_count": int(fe.get("true_prospective_count") or 0)},
            "factor_expression": sanitize_text(payload.get("factor_expression"), max_len=500),
            "economic_rationale": sanitize_text(payload.get("economic_rationale") or payload.get("hypothesis"), max_len=1200),
            "description": sanitize_text(payload.get("description"), max_len=800),
            "research_source": payload.get("source") or payload.get("research_id") or "phase6 alpha library",
            "layer": "RESEARCH_EXPLORATORY",
            "events": [
                {"ts": e["ts"], "event": e["event"], "from_status": e["from_status"], "to_status": e["to_status"], "detail": sanitize_deep(_safe_json(e["detail_json"]))}
                for e in (events_by.get(aid) or [])[:20]
            ],
        }
        if q:
            ql = q.lower()
            hay = f"{aid} {row['name']} {row['family']} {row['status']} {row['economic_rationale'] or ''}".lower()
            if ql not in hay:
                continue
        if status and row["status"] != status:
            continue
        if family and row["family"] != family:
            continue
        items.append(row)
    try:
        items = sort_items(items, sort, {"alpha_id": "alpha_id", "status": "status", "family": "family", "rank_ic": "rank_ic", "hac_t": "hac_t", "sharpe": "sharpe"}, "alpha_id")
    except ValueError as exc:
        raise ValueError(str(exc)) from exc
    if q:
        items.sort(key=lambda r: (int(r.get("_search_boost") or 0), str(r.get("factor_id"))))
    for r in items:
        r.pop("_search_boost", None)
    page_items, page = paginate(items, limit, offset)
    return envelope(ctx, {
        "available": True,
        "items": page_items,
        "n_items": len(page_items),
        "total": page["total"],
        "page": page,
        "filters": {"q": q, "status": status, "family": family},
        "sort": sort,
        "facets": {
            "statuses": _counts([str(i["status"]) for i in items]),
            "families": _counts([str(i["family"]) for i in items]),
            "primary_metric_statuses": _counts([str(i["primary_metric_status"]) for i in items]),
        },
        "layer": "RESEARCH_EXPLORATORY",
        "note": "Phase 6 alpha candidates are exploratory; records without an explicit primary_signal_id are PENDING_CONFIRMATION and never inherit the first Rank IC metric as primary.",
    }, source=ALPHA_SOURCE)


def compare_factors(ctx: Any, ids: list[str]) -> dict[str, Any]:
    clean_ids: list[str] = []
    for i in ids:
        if i and i not in clean_ids:
            clean_ids.append(i)
    if not clean_ids:
        raise ValueError("ids must contain at least one factor_id")
    if len(clean_ids) > 5:
        raise ValueError("compare supports at most 5 factors")
    bundle = _load_bundle(ctx)
    reg_by_id = {str(r.get("factor_id")): r for r in bundle["registry"]}
    unknown = [i for i in clean_ids if i not in reg_by_id]
    if unknown:
        raise ValueError(f"unknown factor id(s): {unknown}")
    factors = [_factor_row(i, reg_by_id[i], bundle) for i in clean_ids]
    matrix_corr = bundle["corr_matrix"]
    corr = []
    for a in clean_ids:
        row = []
        for b in clean_ids:
            if a == b:
                row.append(1.0)
            else:
                row.append(clean_number((matrix_corr.get(a) or {}).get(b)))
        corr.append(row)
    pairwise = []
    for x, a in enumerate(clean_ids):
        for b in clean_ids[x + 1 :]:
            c = clean_number((matrix_corr.get(a) or {}).get(b))
            pairwise.append({"a": a, "b": b, "signal_corr": c, "signal_similarity": (1.0 - abs(c)) if c is not None else None})
    ic_overlay = []
    years: set[str] = set()
    yearly_map: dict[str, dict[str, float | None]] = {}
    for fid in clean_ids:
        y = (bundle["metrics"].get(fid) or {}).get("yearly_rank_ic") or {}
        yearly_map[fid] = {str(k): clean_number(v) for k, v in y.items()}
        years.update(yearly_map[fid])
    for yr in sorted(years):
        ic_overlay.append({"year": yr, **{fid: yearly_map[fid].get(yr) for fid in clean_ids}})
    return envelope(ctx, {
        "available": True,
        "ids": clean_ids,
        "factors": factors,
        "correlation": {"matrix": corr, "labels": clean_ids, "kind": "signal_correlation", "note": "Weekly cross-sectional signal correlation (2016–2025); not factor return correlation."},
        "pairwise": pairwise,
        "factor_return_correlation": {"available": False, "reason": "No persisted per-factor realized-return series artifact; return correlation cannot be computed honestly without recomputation."},
        "top_n_overlap": {"available": False, "reason": "Top-N holdings overlap requires PIT holdings snapshots per factor; not persisted in the read-only artifacts."},
        "signal_similarity": {"basis": "1 - |signal correlation|", "pairwise": pairwise},
        "ic_yearly_overlay": ic_overlay,
        "layer": "RESEARCH_EXPLORATORY",
    }, source=SOURCE)


__all__ = ["SOURCE", "ALPHA_SOURCE", "list_factors", "get_factor", "compare_factors", "list_alphas", "FAMILY_ORDER"]


# ---------------------------------------------------------------------------
# Phase 8.4.2 custom research factor assets (read-only; artifacts/research/*/factors)
# ---------------------------------------------------------------------------
CUSTOM_SOURCE = "artifacts/research/<research_id>/factors asset store (read-only, EXPLORATORY)"

CUSTOM_FAMILY = "Custom Research"


def _read_json_file(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def _load_custom_assets(ctx: Any) -> list[dict[str, Any]]:
    if getattr(ctx, "mode", None) == "DEMO":
        return []

    def loader() -> list[dict[str, Any]]:
        root = ctx.artifacts_dir / "research"
        out: list[dict[str, Any]] = []
        if not root.is_dir():
            return out
        for mp in sorted(root.glob("*/factors/*/versions/*/metadata.json")):
            rec = _read_json_file(mp)
            if not isinstance(rec, dict):
                continue
            try:
                rel = mp.relative_to(root).parts
            except Exception:  # noqa: BLE001
                continue
            rid = str(rec.get("research_id") or rel[0])
            fid = str(rec.get("factor_id") or rel[2])
            ver = str(rec.get("factor_version") or rel[4])
            if not fid or not ver:
                continue
            vdir = mp.parent
            val_rel = rec.get("latest_validation_record")
            val_path = vdir / "validation.json"
            if isinstance(val_rel, str) and val_rel:
                cand = (vdir / val_rel).resolve()
                try:
                    cand.relative_to(vdir.resolve())
                    if cand.is_file():
                        val_path = cand
                except ValueError:
                    pass
            validation = _read_json_file(val_path)
            runs = _read_json_file(vdir / "runs.json")
            reproductions = _read_json_file(vdir / "reproductions.json")
            lifecycle = _read_json_file(vdir / "lifecycle.json")
            code_text = None
            if rec.get("definition_type") == "python":
                fp = vdir / "factor.py"
                if fp.is_file():
                    try:
                        code_text = fp.read_text(encoding="utf-8", errors="replace")[:20000]
                    except Exception:  # noqa: BLE001
                        code_text = None
            executions: list[dict[str, Any]] = []
            ex_root = root / rid / "execution"
            if ex_root.is_dir():
                for rp in sorted(ex_root.glob("exec_*/record.json")):
                    r = _read_json_file(rp)
                    if isinstance(r, dict) and str(r.get("factor_id")) == fid and str(r.get("factor_version")) == ver:
                        executions.append(r)
            experiments: list[dict[str, Any]] = []
            seen_exp_ids: set[str] = set()
            exp_roots: list[tuple[Path, bool]] = []
            own_exp_root = root / rid / "experiments"
            if own_exp_root.is_dir():
                exp_roots.append((own_exp_root, True))
            if root.is_dir():
                for ws in sorted(root.iterdir()):
                    if not ws.is_dir() or ws.name == rid or ws.name in ("phase4", "phase4_1", "phase3", "phase3_5", "phase5", "phase6", "papers"):
                        continue
                    ed = ws / "experiments"
                    if ed.is_dir():
                        exp_roots.append((ed, False))
            for exp_root, is_own in exp_roots:
                for ep in sorted(exp_root.glob("*.json")):
                    e = _read_json_file(ep)
                    if not isinstance(e, dict):
                        continue
                    fd = e.get("factor_definition") if isinstance(e.get("factor_definition"), dict) else {}
                    if str(e.get("factor_id") or fd.get("factor_id") or "") != fid:
                        continue
                    if not is_own and e.get("factor_research_id") != rid:
                        continue
                    eid = str(e.get("experiment_id") or ep.stem)
                    if eid in seen_exp_ids:
                        continue
                    seen_exp_ids.add(eid)
                    experiments.append(e)
            out.append({
                "research_id": rid,
                "factor_id": fid,
                "factor_version": ver,
                "metadata": rec,
                "validation": validation if isinstance(validation, dict) else None,
                "runs": runs if isinstance(runs, list) else [],
                "reproductions": reproductions if isinstance(reproductions, list) else [],
                "lifecycle_events": lifecycle if isinstance(lifecycle, list) else [],
                "executions": executions,
                "experiments": experiments,
                "python_code": code_text,
                "version_dir": str(vdir),
                "registered_at": rec.get("registered_at") or rec.get("created_at") or "",
            })
        out.sort(key=lambda a: (str(a.get("registered_at")), str(a.get("factor_id")), str(a.get("factor_version"))))
        return out

    return ctx.cached("custom_factor_assets", {}, loader, ttl=15.0)


def _custom_correlations(validation: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not isinstance(validation, dict):
        return []
    for chk in validation.get("checks") or []:
        if isinstance(chk, dict) and chk.get("check_id") == "duplicate_factor":
            corrs = ((chk.get("evidence") or {}).get("correlations")) or []
            out = []
            for c in corrs[:10]:
                if isinstance(c, dict) and c.get("rank_corr") is not None:
                    out.append({"factor_id": c.get("factor_id"), "corr": clean_number(c.get("rank_corr"))})
            return out
    return []


def _custom_failure_reason(validation: dict[str, Any] | None, meta: dict[str, Any]) -> str | None:
    if isinstance(validation, dict) and validation.get("failed_checks"):
        details = []
        for chk in validation.get("checks") or []:
            if isinstance(chk, dict) and chk.get("status") == "FAIL":
                details.append(f"{chk.get('check_id')}: {str(chk.get('detail') or '')[:160]}")
        if not details:
            details = [str(x) for x in validation.get("failed_checks")]
        return "; ".join(details)[:600]
    if meta.get("validation_status") == "FAIL":
        return "validation failed (see validation.json)"
    return None


def _custom_factor_row(asset: dict[str, Any], ctx: Any) -> dict[str, Any]:
    meta = asset.get("metadata") or {}
    validation = asset.get("validation")
    runs = asset.get("runs") or []
    latest_run = runs[-1] if runs else {}
    metrics = latest_run.get("metrics") if isinstance(latest_run, dict) else {}
    metrics = metrics if isinstance(metrics, dict) else {}
    fid = str(asset.get("factor_id"))
    ver = str(asset.get("factor_version"))
    lifecycle = str(meta.get("lifecycle_status") or "DRAFT")
    validation_status = str(meta.get("validation_status") or "NOT_VALIDATED")
    passed = bool(meta.get("validation_passed")) if metadata_passed(meta) else None
    corr = _custom_correlations(validation if isinstance(validation, dict) else None)
    source_type = str(meta.get("source_type") or "AGENT_GENERATED")
    expression = meta.get("expression") if meta.get("definition_type") == "expression" else None
    display_expr = expression or f"python:{str(meta.get('code_hash') or '')[:12]}"
    return {
        "factor_id": fid,
        "name": sanitize_text(str(meta.get("factor_name") or fid)),
        "identifier": f"{fid}@{ver}",
        "family": CUSTOM_FAMILY,
        "description": sanitize_text(str(meta.get("description") or "")),
        "formula": sanitize_text(str(meta.get("mathematical_definition") or "")),
        "expression": sanitize_text(str(display_expr)),
        "parameters": meta.get("parameters") or {},
        "direction": meta.get("direction"),
        "frequency": meta.get("frequency"),
        "lookback": meta.get("lookback"),
        "min_observations": None,
        "version": ver,
        "factor_version": ver,
        "implementation_hash": meta.get("code_hash"),
        "data_availability": "research_custom",
        "required_fields": meta.get("required_fields") or [],
        "research_source": f"custom_research:{source_type}",
        "author": meta.get("author_type"),
        "author_type": meta.get("author_type"),
        "research_layer": "EXPLORATORY_CUSTOM_RESEARCH",
        "research_data_version": latest_run.get("data_version") if isinstance(latest_run, dict) else None,
        "lifecycle": lifecycle,
        "lifecycle_status": lifecycle,
        "validation_status": validation_status,
        "validation_passed": passed,
        "definition_type": meta.get("definition_type"),
        "source": "custom_research",
        "source_type": source_type,
        "is_agent_generated": source_type == "AGENT_GENERATED",
        "source_reference": sanitize_text(str(meta.get("source_reference") or "")),
        "research_id": asset.get("research_id"),
        "code_hash": meta.get("code_hash"),
        "content_hash": meta.get("content_hash"),
        "created_at": meta.get("created_at"),
        "rank_ic": clean_number(metrics.get("mean_rank_ic")),
        "icir": clean_number(metrics.get("icir_weekly")),
        "hac_t": clean_number(metrics.get("hac_t")),
        "hac_p": None,
        "q_value_bh": None,
        "coverage": clean_number(metrics.get("coverage_ratio")),
        "turnover": clean_number(metrics.get("mean_one_way_turnover")),
        "correlation": clean_number(corr[0]["corr"]) if corr else None,
        "top_correlations": corr,
        "forward_performance": {
            "status": "NOT_FORWARD_VALIDATED",
            "true_prospective_records": 0,
            "note": "Custom research factor: no true prospective forward validation; results are EXPLORATORY only.",
        },
        "quality_gate": {
            "bias_audit_overall": "NOT_APPLICABLE",
            "screening_status": validation_status,
            "failed_checks": (validation or {}).get("failed_checks") if isinstance(validation, dict) else None,
        },
        "rationale": sanitize_text(str(meta.get("hypothesis") or "")),
        "metrics_available": bool(metrics),
        "detail_available": True,
        "enabled": True,
        "failure_reason": _custom_failure_reason(validation if isinstance(validation, dict) else None, meta),
        "formal_strategy_library": "NOT_PROMOTED (research custom factor asset only; never auto paper trading)",
    }


def metadata_passed(meta: dict[str, Any]) -> bool:
    return "validation_passed" in meta and meta.get("validation_passed") is not None


def _compact_execution_web(rec: dict[str, Any]) -> dict[str, Any]:
    approval = rec.get("approval") if isinstance(rec.get("approval"), dict) else {}
    return {
        "execution_id": rec.get("execution_id"),
        "kind": rec.get("kind"),
        "mode": rec.get("mode"),
        "status": rec.get("status"),
        "backend": rec.get("backend"),
        "isolation_claim": rec.get("isolation_claim"),
        "approved": rec.get("approved"),
        "approver": approval.get("approver"),
        "wall_seconds": clean_number(rec.get("wall_seconds")),
        "cpu_time_s": clean_number(rec.get("cpu_time_s")),
        "peak_memory_mb": clean_number(rec.get("peak_memory_mb")),
        "exit_code": rec.get("exit_code"),
        "error": sanitize_text(str(rec.get("error") or ""))[:300] or None,
        "error_code": rec.get("error_code"),
        "reason": sanitize_text(str(rec.get("reason") or ""))[:400] or None,
        "warnings": sanitize_deep(rec.get("warnings") or []),
        "stdout_tail": sanitize_text(str(rec.get("stdout") or ""))[-1200:] or None,
        "stderr_tail": sanitize_text(str(rec.get("stderr") or ""))[-1200:] or None,
        "install_instructions": sanitize_deep(rec.get("install_instructions") or []),
        "resource_limits_requested": rec.get("resource_limits_requested") or {},
        "limits_not_enforced": rec.get("limits_not_enforced") or [],
        "started_at": rec.get("started_at") or rec.get("created_at"),
        "finished_at": rec.get("finished_at"),
    }


def _web_relative_artifact_path(path: Any, artifacts_dir: Any) -> str | None:
    """Relativize artifact paths under the artifacts dir (never expose absolute local paths)."""
    if not path:
        return None
    try:
        p = Path(str(path)).resolve()
        base = Path(str(artifacts_dir)).resolve()
        rel = p.relative_to(base)
        return "artifacts/" + rel.as_posix()
    except Exception:  # noqa: BLE001
        try:
            return Path(str(path)).name
        except Exception:  # noqa: BLE001
            return None


def _custom_factor_detail(ctx: Any, asset: dict[str, Any]) -> dict[str, Any]:
    meta = asset.get("metadata") or {}
    validation = asset.get("validation") if isinstance(asset.get("validation"), dict) else None
    runs = asset.get("runs") or []
    reproductions = asset.get("reproductions") or []
    executions = asset.get("executions") or []
    experiments = asset.get("experiments") or []
    row = _custom_factor_row(asset, ctx)
    latest_run = runs[-1] if runs else None
    latest_repro = reproductions[-1] if reproductions else None
    latest_exec_by_id = {str(e.get("execution_id")): e for e in executions if isinstance(e, dict)}
    run_view = []
    for r in reversed(runs[-20:]):
        if not isinstance(r, dict):
            continue
        ex = latest_exec_by_id.get(str(r.get("execution_id"))) if r.get("execution_id") else None
        run_view.append({
            "run_id": r.get("run_id"),
            "experiment_id": r.get("experiment_id"),
            "status": "SUCCEEDED" if r.get("result_path") else "RECORDED",
            "created_at": r.get("created_at"),
            "data_version": r.get("data_version"),
            "period": {"start": r.get("start"), "end": r.get("end")},
            "horizon": r.get("horizon"),
            "frequency": r.get("frequency"),
            "parameters": r.get("parameters") or {},
            "metrics": r.get("metrics") or {},
            "backend": r.get("backend"),
            "isolation_claim": r.get("isolation_claim"),
            "factor_code_hash": r.get("factor_code_hash"),
            "execution": _compact_execution_web(ex) if isinstance(ex, dict) else None,
        })
    exp_view = []
    for e in reversed(experiments[-20:]):
        if not isinstance(e, dict):
            continue
        exp_view.append({
            "experiment_id": e.get("experiment_id"),
            "experiment_name": e.get("experiment_name"),
            "status": e.get("status"),
            "created_at": e.get("created_at"),
            "dataset_version": e.get("dataset_version"),
            "study_id": e.get("study_id"),
            "factor_research_id": e.get("factor_research_id"),
            "factor_version": e.get("factor_version"),
            "factor_code_hash": e.get("factor_code_hash"),
            "factor_values_sha256": e.get("factor_values_sha256"),
            "factor_run_id": e.get("factor_run_id"),
            "metrics": e.get("metrics") or {},
            "conclusion": sanitize_text(str(e.get("conclusion") or ""))[:400] or None,
            "error": sanitize_text(str(e.get("error") or ""))[:300] or None,
            "warnings": sanitize_deep(e.get("warnings") or []),
        })
    val_view = None
    if validation:
        failed = []
        warns = []
        for chk in validation.get("checks") or []:
            if not isinstance(chk, dict):
                continue
            item = {
                "check_id": chk.get("check_id"),
                "status": chk.get("status"),
                "critical": chk.get("critical"),
                "detail": sanitize_text(str(chk.get("detail") or ""))[:400],
            }
            if chk.get("status") == "FAIL":
                failed.append(item)
            elif chk.get("status") == "WARN":
                warns.append(item)
        val_view = {
            "status": validation.get("status"),
            "passed": validation.get("passed"),
            "summary": validation.get("summary") or {},
            "failed_checks": failed,
            "warning_checks": warns,
            "checks": [
                {
                    "check_id": c.get("check_id"),
                    "status": c.get("status"),
                    "critical": c.get("critical"),
                    "detail": sanitize_text(str(c.get("detail") or ""))[:300],
                }
                for c in (validation.get("checks") or [])
                if isinstance(c, dict)
            ],
            "validated_at": validation.get("validated_at"),
            "elapsed_seconds": validation.get("elapsed_seconds"),
            "next_actions": sanitize_deep(validation.get("next_actions") or []),
            "warnings": sanitize_deep(validation.get("warnings") or []),
        }
    versions = []
    for a in _load_custom_assets(ctx):
        if a.get("research_id") == asset.get("research_id") and a.get("factor_id") == asset.get("factor_id"):
            am = a.get("metadata") or {}
            versions.append({
                "factor_version": a.get("factor_version"),
                "definition_type": am.get("definition_type"),
                "code_hash": am.get("code_hash"),
                "metadata_hash": am.get("metadata_hash"),
                "content_hash": am.get("content_hash"),
                "lifecycle_status": am.get("lifecycle_status"),
                "validation_status": am.get("validation_status"),
                "created_at": am.get("created_at"),
                "registered_at": am.get("registered_at"),
                "active_in_view": a.get("factor_version") == asset.get("factor_version"),
            })
    runs_summary = [
        _compact_execution_web(e) for e in executions[-20:] if isinstance(e, dict)
    ]
    # keep resource/usage summary of latest execution
    latest_exec = runs_summary[-1] if runs_summary else None
    custom = {
        "research_id": asset.get("research_id"),
        "factor_id": asset.get("factor_id"),
        "factor_version": asset.get("factor_version"),
        "source_type": meta.get("source_type"),
        "is_agent_generated": meta.get("source_type") == "AGENT_GENERATED",
        "source_reference": sanitize_text(str(meta.get("source_reference") or "")),
        "author_type": meta.get("author_type"),
        "definition_type": meta.get("definition_type"),
        "expression": sanitize_text(str(meta.get("expression") or "")) or None,
        "python_code": sanitize_text(str(asset.get("python_code") or ""))[:20000] if asset.get("python_code") else None,
        "mathematical_definition": sanitize_text(str(meta.get("mathematical_definition") or "")),
        "required_fields": meta.get("required_fields") or [],
        "lookback": meta.get("lookback"),
        "frequency": meta.get("frequency"),
        "parameters": meta.get("parameters") or {},
        "code_hash": meta.get("code_hash"),
        "metadata_hash": meta.get("metadata_hash"),
        "content_hash": meta.get("content_hash"),
        "lifecycle_status": meta.get("lifecycle_status"),
        "validation_status": meta.get("validation_status"),
        "lifecycle_events": sanitize_deep(asset.get("lifecycle_events") or []),
        "versions": versions,
        "validation": val_view,
        "runs": run_view,
        "experiments": exp_view,
        "executions": runs_summary,
        "latest_execution": latest_exec,
        "reproduction": {
            "latest": sanitize_deep(latest_repro) if isinstance(latest_repro, dict) else None,
            "history": sanitize_deep(reproductions[-10:]),
            "status": (latest_repro or {}).get("classification") if isinstance(latest_repro, dict) else "NOT_REPRODUCED",
        },
        "failure_reason": row["failure_reason"],
        "report": {
            "result_path": _web_relative_artifact_path(
                latest_run.get("result_path") if isinstance(latest_run, dict) else None,
                getattr(ctx, "artifacts_dir", ""),
            ),
            "values_path": _web_relative_artifact_path(
                ((latest_run.get("values_info") or {}).get("values_path")) if isinstance(latest_run, dict) and isinstance(latest_run.get("values_info"), dict) else None,
                getattr(ctx, "artifacts_dir", ""),
            ),
            "research_workspace": f"artifacts/research/{asset.get('research_id')}/",
            "note": "Read-only artifact references; research reports are generated by the lab CLI.",
        },
        "formal_strategy_library": "NOT_PROMOTED (research custom factor asset only; never auto paper trading)",
        "honesty_note": (
            "Custom research factor validated by Phase 8.4.2 checks; results are EXPLORATORY and not an alpha verdict. "
            "Python execution uses reviewed trusted local subprocess (NOT an OS sandbox) unless isolated container backend is available."
        ),
    }
    sections = {
        "custom_factor": custom,
        "definition": {
            "name": row["name"], "identifier": row["identifier"], "description": row["description"],
            "formula": row["formula"], "parameters": row["parameters"], "direction": row["direction"],
            "frequency": row["frequency"], "lookback": row["lookback"], "min_observations": row["min_observations"],
            "version": row["version"], "implementation_hash": row["implementation_hash"],
            "data_availability": row["data_availability"], "research_layer": row["research_layer"],
            "source": "custom_research", "source_type": row["source_type"],
            "is_agent_generated": row["is_agent_generated"], "definition_type": row["definition_type"],
            "factor_version": row["factor_version"], "validation_status": row["validation_status"],
        },
        "source_paper": {
            "paper_ids": [], "research_source": row["research_source"], "author": row["author"],
            "note": "Custom research factor asset (source: research workspace); no linked paper registry entry.",
        },
        "dependencies": {"required_fields": row["required_fields"], "lookback": row["lookback"], "min_observations": None},
        "expression": {"formula": row["formula"], "parameters": row["parameters"], "implementation_hash": row["implementation_hash"]},
        "research_history": {
            "available": bool(exp_view), "screening_data_version": row["research_data_version"],
            "layer": "EXPLORATORY_CUSTOM_RESEARCH", "screening_factors": len(versions),
            "notes": [
                "Custom research factor asset under artifacts/research/<research_id>/factors/ (read-only view).",
                "Not in the built-in Factor Registry; never auto-enters paper trading or formal strategy library.",
            ],
        },
        "ic_series": {"available": False, "granularity": None, "series": [], "monthly_series": [], "monthly_granularity_note": "No persisted IC series for custom research factor; see run metrics in the custom factor panel."},
        "rolling_ic": {"available": False, "series": [], "reason": "No persisted per-factor rolling IC series for custom research factors."},
        "quantile_returns": {"available": False, "groups": [], "note": "Quantile tables are stored in the factor run result artifact; not persisted in the read-only factor library view."},
        "monotonicity": {"available": False, "monotonicity": None, "yearly_sign_consistency": None, "top_minus_bottom_5d": None},
        "style_exposure": {"available": False, "style_rank_corr": {}, "industry_rank_r2": None, "note": "Style/risk exposures unavailable for custom research factors."},
        "cost_sensitivity": {"available": False, "estimated_roundtrip_cost_bps": None, "top_decile_turnover_weekly": None, "bottom_decile_turnover_weekly": None, "turnover": None, "annualized_cost_drag": None, "note": "Custom factor runs are factor evaluations only; no portfolio cost model applied."},
        "correlation": {"available": bool(row["top_correlations"]), "top_correlations": row["top_correlations"], "high_corr_pairs": [], "opposite_equivalent_pairs": [], "note": "Built-in factor rank correlations from the duplicate-factor validation check (small sample)."},
        "independent_predictive": {"incremental_ic_approx": None, "q_value_bh_5d": None, "hac_t": row["hac_t"], "same_formula_window_group": [], "note": "Not computed for custom research factors."},
        "forward_validation": {"status": "NOT_FORWARD_VALIDATED", "true_prospective_records": 0, "note": "No true prospective forward validation for custom research factors; historical exploration is not forward evidence.", "forward_ledger_page": "/forward"},
        "limitations": {
            "reasons": [row["failure_reason"]] if row["failure_reason"] else [],
            "barred_reasons": [],
            "bias_checks": {"validation_status": row["validation_status"]} if row["validation_status"] else {},
            "severely_biased": None,
            "notes": [
                "Custom research factor: EXPLORATORY only; validation PASS is not an alpha verdict.",
                "2016–2025 data has been viewed in earlier phases: not independent out-of-sample evidence.",
                "Python custom code executes only after explicit review approval via the execution backend; trusted subprocess is NOT an OS sandbox when container backend is unavailable.",
            ],
        },
        "linked": {"alphas": [], "studies": [], "experiments": exp_view, "papers": []},
    }
    return envelope(ctx, {"available": True, "factor": row, "sections": sections, "metrics": {"custom_factor": custom}}, source=CUSTOM_SOURCE, as_of=None)
