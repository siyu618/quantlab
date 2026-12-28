"""Phase 3.5 factor screening/governance over the full registered library.

Evaluates every registered factor on weekly signal dates (2016-2025):
reliability (RankIC/ICIR/HAC t/BH-FDR q), decay (horizons 1/5/10/20), decile
monotonicity, extreme-decile stability/turnover/cost proxy, yearly stability,
style/industry exposure, cross-factor correlation/clustering, duplicate/
opposite detection, same-formula-different-window groups, extreme-tail
coverage and the unified bias audit.

Screening is **descriptive/exploratory**; factor selection/direction/clustering
used by models is performed separately inside each walk-forward training
window using only that window's realized labels.  Weekly factor matrices are
cached under artifacts/research/phase3_5/factor_cache for downstream models.
"""

from __future__ import annotations

import datetime as dt
import json
import math
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.alpha.selection import factor_family
from quantlab.alpha.weighting import _rank01, hac_t_and_p
from quantlab.data.remediation import load_overlay
from quantlab.experiments.low_liquidity_research import execution_aware_forward_returns
from quantlab.universe.calendar import TradingCalendar
from quantlab.validation.bias_audit import BiasAuditEngine, bh_fdr

DEFAULT_OVERLAY = "research/phase3_5/remediation/float_shares_remediated.parquet"


def weekly_signal_dates(panel: Any, start: dt.date, end: dt.date) -> tuple[list[int], list[dt.date]]:
    """Signal dates (rows in panel.calendar) for weekly engine rebalances."""
    cal = TradingCalendar(tuple(panel.calendar))
    pairs = cal.rebalance_execution_dates(start=start, end=end, frequency="weekly")
    rows: list[int] = []
    dates: list[dt.date] = []
    for _exec_d, prev in pairs:
        if prev is None:
            continue
        row = panel.date_row(prev)
        if row is not None:
            rows.append(int(row))
            dates.append(prev)
    # dedupe preserving order
    seen = set()
    out_rows, out_dates = [], []
    for r, d in zip(rows, dates, strict=True):
        if r not in seen:
            seen.add(r)
            out_rows.append(r)
            out_dates.append(d)
    return out_rows, out_dates


def _clean(x: Any) -> Any:
    if isinstance(x, float):
        return x if math.isfinite(x) else None
    if isinstance(x, (np.floating,)):
        v = float(x)
        return v if math.isfinite(v) else None
    if isinstance(x, (np.integer,)):
        return int(x)
    if isinstance(x, dict):
        return {str(k): _clean(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [_clean(v) for v in x]
    return x


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )
    tmp.replace(path)


def _ic_for_date(f: np.ndarray, y: np.ndarray, ok: np.ndarray, min_names: int = 30) -> tuple[float | None, float | None]:
    m = ok & np.isfinite(f) & np.isfinite(y)
    if m.sum() < min_names:
        return None, None
    fv = f[m].astype(np.float64)
    yv = y[m].astype(np.float64)
    if np.std(fv) <= 0 or np.std(yv) <= 0:
        return None, None
    pear = float(np.corrcoef(fv, yv)[0, 1])
    rf = _rank01(fv)
    ry = _rank01(yv)
    rank = float(np.corrcoef(rf, ry)[0, 1]) if np.std(rf) > 0 and np.std(ry) > 0 else float("nan")
    return (pear if math.isfinite(pear) else None, rank if math.isfinite(rank) else None)


def run_factor_screening(
    store: Any,
    *,
    start_date: dt.date = dt.date(2016, 1, 1),
    end_date: dt.date = dt.date(2025, 12, 31),
    out_dir: Path | str | None = None,
    overlay: pl.DataFrame | None = None,
    progress: Any = None,
    save_weekly_matrices: bool = True,
    run_bias_audit: bool = True,
    run_lookahead: bool = True,
    factor_ids: list[str] | None = None,
    force: bool = False,
) -> dict[str, Any]:
    from quantlab.factors.base import get_default_registry
    from quantlab.factors.registry import normalize_factor

    out = Path(out_dir) if out_dir is not None else Path(store.settings.artifacts_dir) / "research" / "phase3_5"
    out.mkdir(parents=True, exist_ok=True)
    cache_dir = out / "factor_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    summary_path = out / "factor_screening.json"
    if summary_path.exists() and not force and factor_ids is None:
        return json.loads(summary_path.read_text(encoding="utf-8"))

    def log(msg: str) -> None:
        print(f"[screening] {msg}", flush=True)
        if callable(progress):
            progress(msg)

    if overlay is None:
        p = Path(store.settings.artifacts_dir) / DEFAULT_OVERLAY
        if p.exists():
            overlay = load_overlay(p)
    engine = BiasAuditEngine(
        store,
        start_date=start_date,
        end_date=end_date,
        overlay=overlay,
        use_remediation=False,
        progress=log,
        cache_factors=False,
    )
    panel = engine.panel()
    reg = get_default_registry()
    if factor_ids is None:
        factor_ids = sorted(d["factor_id"] for d in reg.list())
    factor_ids = [normalize_factor(f) for f in factor_ids]
    log(f"registered factors: {len(factor_ids)}; panel {panel.n_days}x{panel.n_syms}")
    rows_sig, dates_sig = weekly_signal_dates(panel, start_date, end_date)
    log(f"weekly signal dates: {len(dates_sig)} ({dates_sig[0]}..{dates_sig[-1]})")
    n_w = len(rows_sig)
    n_s = panel.n_syms
    # weekly forward returns for horizons
    fwd_weekly: dict[int, np.ndarray] = {}
    for h in (1, 5, 10, 20):
        full = execution_aware_forward_returns(panel, h)
        fwd_weekly[h] = full[np.asarray(rows_sig, dtype=np.int64)].astype(np.float32)
        log(f"weekly forward returns h={h} ready")
    elig_w = panel.eligibility(st_source="legacy")[np.asarray(rows_sig, dtype=np.int64)]
    # reference weekly matrices for style/industry exposure
    ref_names = [
        "log_market_cap",
        "log_float_market_cap",
        "amount_mean_20",
        "volatility_20",
        "reversal_20",
        "momentum_20",
        "log_price",
        "listing_age",
    ]
    ref_mats: dict[str, np.ndarray] = {}
    for rn in ref_names:
        try:
            d = engine.factor_dense(rn, cache=False)
            ref_mats[rn] = d[np.asarray(rows_sig, dtype=np.int64)].astype(np.float32)
        except Exception as exc:  # noqa: BLE001
            log(f"ref factor {rn} failed: {exc}")
    # industry matrix on weekly dates
    ind_w = panel.industry_code[np.asarray(rows_sig, dtype=np.int64)]
    # cache forward ranks per horizon for speed? compute per date lazily
    metrics_rows: list[dict[str, Any]] = []
    weekly_mats: dict[str, np.ndarray] = {}
    audit_inputs: dict[str, dict[str, Any]] = {}
    t_all = time.time()
    for fi, fid in enumerate(factor_ids):
        t0 = time.time()
        log(f"[{fi+1}/{len(factor_ids)}] {fid}")
        defn = reg.get(fid)
        try:
            dense = engine.factor_dense(fid, cache=False)
        except Exception as exc:  # noqa: BLE001
            metrics_rows.append(
                {
                    "factor": fid,
                    "category": defn.category,
                    "family": factor_family(fid, defn.category),
                    "direction": defn.direction,
                    "data_availability": defn.data_availability,
                    "compute_error": f"{type(exc).__name__}: {exc}",
                    "status": "invalid",
                    "reasons": ["compute_error"],
                }
            )
            audit_inputs[fid] = {"ic": None, "p": None}
            continue
        fmat = dense[np.asarray(rows_sig, dtype=np.int64)].astype(np.float32)
        weekly_mats[fid] = fmat
        if save_weekly_matrices:
            np.save(cache_dir / f"{fid}.npy", fmat)
        finite = np.isfinite(fmat) & elig_w
        denom = int(elig_w.sum())
        coverage = float(finite.sum() / denom) if denom else 0.0
        # per-date coverage
        per_date = []
        ic_by_h: dict[int, list[float]] = {h: [] for h in (1, 5, 10, 20)}
        pear_by_h: dict[int, list[float]] = {h: [] for h in (1, 5, 10, 20)}
        group_returns: list[list[float]] = [[], [], [], [], []]
        top_sets: list[set[int]] = []
        bot_sets: list[set[int]] = []
        yearly_rank: dict[int, list[float]] = defaultdict(list)
        style_corr_acc: dict[str, list[float]] = {rn: [] for rn in ref_names}
        ind_r2: list[float] = []
        # precompute ref ranks per date lazily (only if enough)
        for wi in range(n_w):
            ok = elig_w[wi] & np.isfinite(fmat[wi])
            if int(ok.sum()) < 30:
                per_date.append(0.0)
                continue
            per_date.append(float(ok.sum() / max(int(elig_w[wi].sum()), 1)))
            frow = fmat[wi]
            rf_all = np.full(n_s, np.nan)
            rf_all[ok] = _rank01(frow[ok].astype(np.float64))
            for h in (1, 5, 10, 20):
                pear, rank = _ic_for_date(frow, fwd_weekly[h][wi], elig_w[wi])
                if rank is not None:
                    ic_by_h[h].append(rank)
                    if pear is not None:
                        pear_by_h[h].append(pear)
                    if h == 5:
                        yearly_rank[dates_sig[wi].year].append(rank)
            y5 = fwd_weekly[5][wi]
            m5 = ok & np.isfinite(y5)
            if m5.sum() >= 30:
                cols = np.flatnonzero(m5)
                vals = frow[cols]
                order = np.argsort(vals, kind="mergesort")
                parts = np.array_split(order, 5)
                for gi, grp in enumerate(parts):
                    if len(grp):
                        group_returns[gi].append(float(np.mean(y5[cols[grp]])))
                k = max(1, len(cols) // 10)
                top_set = set(cols[order[-k:]].tolist())
                bot_set = set(cols[order[:k]].tolist())
                top_sets.append(top_set)
                bot_sets.append(bot_set)
            # style correlations (sample every 2nd week)
            if wi % 2 == 0:
                for rn, rmat in ref_mats.items():
                    okr = ok & np.isfinite(rmat[wi])
                    if okr.sum() >= 100:
                        a = _rank01(frow[okr].astype(np.float64))
                        b = _rank01(rmat[wi][okr].astype(np.float64))
                        if np.std(a) > 0 and np.std(b) > 0:
                            c = float(np.corrcoef(a, b)[0, 1])
                            if math.isfinite(c):
                                style_corr_acc[rn].append(c)
                # industry R^2 of factor ranks on industry dummies
                codes = ind_w[wi]
                ok_ind = ok & (codes > 0)
                if ok_ind.sum() >= 100:
                    rv = rf_all[ok_ind]
                    cv = codes[ok_ind]
                    uniq = np.unique(cv)
                    if len(uniq) >= 2:
                        between = 0.0
                        total_ss = float(((rv - rv.mean()) ** 2).sum())
                        for u in uniq:
                            mu = rv[cv == u]
                            between += len(mu) * float((mu.mean() - rv.mean()) ** 2)
                        if total_ss > 0:
                            ind_r2.append(float(between / total_ss))
        r5 = np.asarray(ic_by_h[5], dtype=np.float64)
        if len(r5) >= 2:
            mean_ic = float(r5.mean())
            sd = float(r5.std(ddof=1))
            icir = mean_ic / sd if sd > 0 else None
            t, p = hac_t_and_p(r5.tolist(), 1)
        elif len(r5) == 1:
            mean_ic, sd, icir, t, p = float(r5[0]), None, None, None, None
        else:
            mean_ic = sd = icir = t = p = None
        # decile turnover / cost proxy
        def _turnover(sets: list[set[int]]) -> float | None:
            vals = []
            for a, b in zip(sets[:-1], sets[1:], strict=True):
                if a or b:
                    vals.append(1.0 - len(a & b) / max(len(a | b), 1))
            return float(np.mean(vals)) if vals else None

        top_to = _turnover(top_sets)
        bot_to = _turnover(bot_sets)
        # rank stability (consecutive weekly rank correlation)
        rank_corrs = []
        prev_r = None
        for wi in range(n_w):
            ok = elig_w[wi] & np.isfinite(fmat[wi])
            rvec = np.full(n_s, np.nan)
            if ok.sum() >= 30:
                rvec[ok] = _rank01(fmat[wi][ok].astype(np.float64))
            if prev_r is not None:
                common = np.isfinite(rvec) & np.isfinite(prev_r)
                if common.sum() >= 100:
                    c = float(np.corrcoef(rvec[common], prev_r[common])[0, 1])
                    if math.isfinite(c):
                        rank_corrs.append(c)
            prev_r = rvec
        rank_stability = float(np.mean(rank_corrs)) if rank_corrs else None
        # yearly
        yearly_ic = {str(y): float(np.mean(v)) for y, v in sorted(yearly_rank.items()) if v}
        sign_cons = None
        if yearly_ic and mean_ic is not None:
            sign = 1 if mean_ic >= 0 else -1
            sign_cons = float(
                sum(1 for v in yearly_ic.values() if (v >= 0) == (sign > 0)) / len(yearly_ic)
            )
        # monotonicity and spread
        gm = [float(np.mean(g)) for g in group_returns if g]
        spread = (gm[-1] - gm[0]) if len(gm) >= 2 else None
        mono = None
        if len(gm) >= 2:
            mono = float(sum(1 for a, b in zip(gm[:-1], gm[1:], strict=True) if b >= a) / (len(gm) - 1))
        # extreme tail coverage by market cap
        tail_ratio = None
        cap = ref_mats.get("log_market_cap")
        if cap is not None:
            bot_cov, top_cov = [], []
            for wi in range(0, n_w, 2):
                ok = elig_w[wi] & np.isfinite(cap[wi])
                if ok.sum() < 50:
                    continue
                c = cap[wi]
                lo = np.quantile(c[ok], 0.2)
                hi = np.quantile(c[ok], 0.8)
                mb = ok & (c <= lo)
                mt = ok & (c >= hi)
                if mb.sum():
                    bot_cov.append(float(np.isfinite(fmat[wi][mb]).mean()))
                if mt.sum():
                    top_cov.append(float(np.isfinite(fmat[wi][mt]).mean()))
            if bot_cov and top_cov:
                tb = float(np.mean(bot_cov))
                tt = float(np.mean(top_cov))
                tail_ratio = (tb / tt) if tt > 0 else None
        reasons: list[str] = []
        if coverage < 0.5:
            reasons.append(f"low_coverage:{coverage:.3f}")
        if defn.data_availability != "available":
            reasons.append(f"data_availability:{defn.data_availability}")
        if mean_ic is None or len(r5) < 30:
            reasons.append("insufficient_ic_dates")
        elif abs(mean_ic) < 0.005:
            reasons.append("weak_abs_rank_ic")
        if mean_ic is None:
            reasons.append("invalid")
        if tail_ratio is not None and tail_ratio < 0.5:
            reasons.append("extreme_tail_coverage_failure")
        status = "valid"
        if "invalid" in reasons or any(r.startswith("data_availability:unavailable") for r in reasons):
            status = "invalid"
        elif reasons:
            status = "warning"
        row = {
            "factor": fid,
            "category": defn.category,
            "family": factor_family(fid, defn.category),
            "direction_definition": defn.direction,
            "higher_is_better": defn.direction == "higher_is_better",
            "version": defn.version,
            "implementation_hash": defn.implementation_hash,
            "data_availability": defn.data_availability,
            "lookback": defn.lookback,
            "coverage": coverage,
            "coverage_daily_min": float(np.min(per_date)) if per_date else None,
            "coverage_daily_mean": float(np.mean(per_date)) if per_date else None,
            "n_ic_dates": int(len(r5)),
            "mean_rank_ic_5d": mean_ic,
            "rank_ic_std_5d": sd,
            "rank_icir_5d": icir,
            "rank_ic_hac_t": t,
            "rank_ic_hac_p": p,
            "pearson_ic_mean_5d": float(np.mean(pear_by_h[5])) if pear_by_h[5] else None,
            "rank_ic_1d": float(np.mean(ic_by_h[1])) if ic_by_h[1] else None,
            "rank_ic_5d": float(np.mean(ic_by_h[5])) if ic_by_h[5] else None,
            "rank_ic_10d": float(np.mean(ic_by_h[10])) if ic_by_h[10] else None,
            "rank_ic_20d": float(np.mean(ic_by_h[20])) if ic_by_h[20] else None,
            "decay_ratio_20d_over_5d": (
                float(np.mean(ic_by_h[20]) / np.mean(ic_by_h[5]))
                if ic_by_h[20] and ic_by_h[5] and abs(float(np.mean(ic_by_h[5]))) > 1e-12
                else None
            ),
            "quintile_mean_forward_returns_5d": gm,
            "top_minus_bottom_5d": spread,
            "monotonicity": mono,
            "rank_stability_weekly": rank_stability,
            "top_decile_turnover_weekly": top_to,
            "bottom_decile_turnover_weekly": bot_to,
            "estimated_roundtrip_cost_bps": _cost_proxy(top_to),
            "yearly_rank_ic": yearly_ic,
            "yearly_sign_consistency": sign_cons,
            "style_rank_corr": {
                rn: (float(np.mean(v)) if v else None) for rn, v in style_corr_acc.items()
            },
            "industry_rank_r2": float(np.mean(ind_r2)) if ind_r2 else None,
            "tail_coverage_bottom20_over_top20": tail_ratio,
            "status": status,
            "reasons": reasons,
            "elapsed_s": round(time.time() - t0, 2),
        }
        metrics_rows.append(row)
        audit_inputs[fid] = {
            "rank_ic_mean": mean_ic,
            "rank_ic_hac_t": t,
            "rank_ic_hac_p": p,
            "n_dates": int(len(r5)),
            "horizon_days": 5,
        }
        log(
            f"  {fid}: rankIC={mean_ic if mean_ic is None else round(mean_ic,4)} "
            f"t={t if t is None else round(t,2)} cov={coverage:.2f} status={status} ({time.time()-t0:.1f}s)"
        )
    # BH-FDR q across factors using 5d HAC p-values
    p_list = [
        (audit_inputs.get(r["factor"]) or {}).get("rank_ic_hac_p") if r.get("factor") else None
        for r in metrics_rows
    ]
    q_list = bh_fdr(p_list)
    by_factor: dict[str, dict[str, Any]] = {}
    for r, q in zip(metrics_rows, q_list, strict=True):
        r["q_value_bh_5d"] = q
        if q is not None and q > 0.10 and r.get("status") == "valid":
            r["status"] = "warning"
            r.setdefault("reasons", []).append(f"fdr_q:{q:.3f}>0.10")
        by_factor[r["factor"]] = r
    # correlation matrix on weekly matrices (subsample dates)
    log("computing cross-factor correlation matrix...")
    corr_names = [f for f in factor_ids if f in weekly_mats]
    corr = np.full((len(corr_names), len(corr_names)), np.nan)
    if corr_names:
        acc = np.zeros((len(corr_names), len(corr_names)), dtype=np.float64)
        cnt = 0
        step = max(1, n_w // 128)
        for wi in range(0, n_w, step):
            Z = np.zeros((len(corr_names), n_s), dtype=np.float64)
            for j, f in enumerate(corr_names):
                row = weekly_mats[f][wi]
                ok = elig_w[wi] & np.isfinite(row)
                if ok.sum() >= 30:
                    z = np.zeros(n_s)
                    rv = _rank01(row[ok].astype(np.float64))
                    if np.std(rv) > 0:
                        z[ok] = (rv - rv.mean()) / rv.std()
                    Z[j] = z
            # pairwise corr with missing-as-zero approximation
            c = (Z @ Z.T) / n_s
            acc += c
            cnt += 1
        if cnt:
            corr = acc / cnt
            np.fill_diagonal(corr, 1.0)
            corr = np.clip(corr, -1.0, 1.0)
    # duplicate/opposite/same-formula clusters
    high_corr_pairs = []
    opposite_pairs = []
    for i in range(len(corr_names)):
        for j in range(i + 1, len(corr_names)):
            c = corr[i, j]
            if not np.isfinite(c):
                continue
            if c >= 0.90:
                high_corr_pairs.append(
                    {"a": corr_names[i], "b": corr_names[j], "corr": float(c)}
                )
            if c <= -0.90:
                opposite_pairs.append(
                    {"a": corr_names[i], "b": corr_names[j], "corr": float(c)}
                )
    base_groups: dict[str, list[str]] = defaultdict(list)
    import re

    for f in corr_names:
        base_groups[re.sub(r"(_\d+)+$", "", f)].append(f)
    same_formula = {k: v for k, v in base_groups.items() if len(v) > 1}
    # approximate incremental IC from correlation matrix and IC vector
    incremental: dict[str, float | None] = {}
    if corr_names:
        m = np.array(
            [float(by_factor[f].get("mean_rank_ic_5d") or 0.0) for f in corr_names]
        )
        c_filled = np.where(np.isfinite(corr), corr, 0.0)
        c_reg = c_filled + 0.05 * np.eye(len(corr_names))
        try:
            inv = np.linalg.inv(c_reg)
        except np.linalg.LinAlgError:
            inv = np.linalg.pinv(c_reg)
        inc = inv @ m
        for j, f in enumerate(corr_names):
            diag = abs(float(inv[j, j]))
            incremental[f] = float(inc[j] / math.sqrt(diag)) if diag > 0 else None
    for f, v in incremental.items():
        if f in by_factor:
            by_factor[f]["incremental_ic_approx"] = v
    # bias audit per factor
    audit_summary: dict[str, Any] = {}
    if run_bias_audit:
        log("running unified bias audit per factor...")
        universe_audit = engine.audit_universe()
        # avoid double compute inside audit_factor by reusing dense? audit_factor recomputes
        audit_results: dict[str, Any] = {}
        for ai, fid in enumerate(factor_ids):
            if fid not in by_factor or by_factor[fid].get("compute_error"):
                continue
            log(f"[audit {ai+1}/{len(factor_ids)}] {fid}")
            icr = dict(audit_inputs.get(fid) or {})
            try:
                ar = engine.audit_factor(
                    fid,
                    ic=icr,
                    q_value=by_factor[fid].get("q_value_bh_5d"),
                    p_value=icr.get("rank_ic_hac_p"),
                    library_size=len(factor_ids),
                    run_lookahead=run_lookahead,
                    cache=False,
                )
            except Exception as exc:  # noqa: BLE001
                ar = {
                    "target": "factor",
                    "factor": fid,
                    "overall_level": "INCONCLUSIVE",
                    "eligible_for_formal_alpha": False,
                    "barred_reasons": [f"audit_error:{type(exc).__name__}:{exc}"],
                    "checks": {},
                }
            audit_results[fid] = ar
            by_factor[fid]["bias_audit_overall"] = ar.get("overall_level")
            by_factor[fid]["eligible_for_formal_alpha"] = ar.get("eligible_for_formal_alpha")
            by_factor[fid]["barred_reasons"] = ar.get("barred_reasons")
            by_factor[fid]["bias_checks"] = {
                b: (c or {}).get("level") for b, c in (ar.get("checks") or {}).items()
            }
            by_factor[fid]["severely_biased"] = ar.get("severely_biased")
        level_counts: dict[str, int] = {}
        barred = []
        for fid, ar in audit_results.items():
            lvl = str(ar.get("overall_level"))
            level_counts[lvl] = level_counts.get(lvl, 0) + 1
            if not ar.get("eligible_for_formal_alpha", False):
                barred.append(fid)
        audit_summary = {
            "universe": universe_audit,
            "level_counts": level_counts,
            "n_factors_audited": len(audit_results),
            "n_barred_from_formal_alpha": len(barred),
            "barred_factors": sorted(barred),
            "factor_audits": audit_results,
        }
        _write_json(out / "factor_bias_audit.json", _clean(audit_summary))
    # duplicate / opposite mark in rows
    high_pairs_by_factor: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for p in high_corr_pairs:
        high_pairs_by_factor[p["a"]].append(p)
        high_pairs_by_factor[p["b"]].append(p)
    for r in metrics_rows:
        f = r["factor"]
        r["high_corr_pairs"] = high_pairs_by_factor.get(f, [])[:10]
        r["opposite_equivalent_pairs"] = [
            p for p in opposite_pairs if p["a"] == f or p["b"] == f
        ][:10]
        r["same_formula_window_group"] = same_formula.get(
            re.sub(r"(_\d+)+$", "", f), []
        )
        # mark duplicate/opposite-equivalent reasons
        if r.get("high_corr_pairs") and not r.get("compute_error"):
            rep = max(
                [p["a"] for p in r["high_corr_pairs"] if p["a"] != f]
                + [p["b"] for p in r["high_corr_pairs"] if p["b"] != f],
                key=lambda x: abs(float(by_factor.get(x, {}).get("mean_rank_ic_5d") or 0.0)),
                default=None,
            )
            if rep and abs(float(by_factor.get(rep, {}).get("mean_rank_ic_5d") or 0.0)) >= abs(
                float(r.get("mean_rank_ic_5d") or 0.0)
            ):
                r.setdefault("reasons", []).append(f"high_corr_duplicate:{rep}")
        if r.get("opposite_equivalent_pairs"):
            r.setdefault("reasons", []).append("opposite_equivalent")
    # save
    valid_rows = [r for r in metrics_rows if r.get("status") == "valid"]
    payload = {
        "schema": "phase3_5_factor_screening_v1",
        "research_stage": "exploratory",
        "data_version": engine.panel().data_version,
        "overlay_source": engine.overlay_source,
        "window": {"start": str(start_date), "end": str(end_date)},
        "n_factors_registered": len(factor_ids),
        "n_factors_computed": len([r for r in metrics_rows if not r.get("compute_error")]),
        "n_factors_valid_screening": len(valid_rows),
        "factor_metrics": by_factor,
        "correlation": {
            "factors": corr_names,
            "matrix": corr.tolist() if corr_names else [],
        },
        "duplicates": {
            "high_corr_pairs_0.90": high_corr_pairs,
            "opposite_equivalent_pairs_-0.90": opposite_pairs,
            "same_formula_different_window": same_formula,
        },
        "bias_audit": {
            "level_counts": audit_summary.get("level_counts"),
            "n_factors_audited": audit_summary.get("n_factors_audited"),
            "n_barred_from_formal_alpha": audit_summary.get("n_barred_from_formal_alpha"),
            "barred_factors": audit_summary.get("barred_factors"),
            "universe_overall_level": (universe_audit.get("overall_level") if run_bias_audit else None),
        },
        "weekly_cache": {
            "dir": str(cache_dir),
            "dates": [str(d) for d in dates_sig],
            "rows": rows_sig,
            "symbols_count": n_s,
            "n_matrices": len(weekly_mats),
        },
        "elapsed_seconds": round(time.time() - t_all, 2),
        "notes": [
            "Screening is descriptive/exploratory over 2016-2025 (already viewed); not a confirmatory test.",
            "Factor selection/direction/clustering for models is performed inside walk-forward training windows only.",
            "RankIC across factors uses weekly signal dates; q-values are BH-FDR across the registered library.",
            "Approximate incremental IC is derived from the cross-factor correlation matrix and IC vector; not a causal orthogonal Alpha.",
        ],
    }
    _write_json(out / "factor_screening.json", _clean(payload))
    pl.DataFrame(metrics_rows, infer_schema_length=None).write_parquet(out / "factor_metrics.parquet")
    if corr_names:
        pl.DataFrame(
            {"factor": corr_names, **{f: corr[i] for i, f in enumerate(corr_names)}}
        ).write_parquet(out / "factor_correlation.parquet")
    # save cache metadata
    _write_json(
        cache_dir / "index.json",
        {
            "dates": [str(d) for d in dates_sig],
            "rows": rows_sig,
            "symbols_file": "symbols.npy",
            "n_symbols": n_s,
            "factors": sorted(weekly_mats.keys()),
            "note": "Weekly signal-date factor matrices float32 [n_dates, n_symbols]; research data only.",
        },
    )
    np.save(cache_dir / "symbols.npy", np.array(panel.symbols, dtype=object), allow_pickle=True)
    log(f"factor screening written to {summary_path}; elapsed {time.time()-t_all:.1f}s")
    return _clean(payload)


def _cost_proxy(top_to: float | None) -> float | None:
    if top_to is None:
        return None
    # one-way top-decile turnover per week -> annualized two-way cost at 13bp/one-way round-trip proxy
    return float(top_to * 52.0 * 13.0)
