"""Training-only factor screening, clustering and governance."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from typing import Any

import numpy as np

from quantlab.alpha.base import AlphaDataset, FactorSelectorConfig, FactorSelectorResult
from quantlab.alpha.weighting import (
    compute_factor_correlations,
    cross_sectional_transform,
    hac_t_and_p,
    ic_series_for_factor,
    realized_indices_for_as_of,
)

_WINDOW_SUFFIX = re.compile(r"(_\d+)+$")

_FAMILY_OVERRIDES: dict[str, str] = {
    "market_cap": "Size",
    "log_market_cap": "Size",
    "float_market_cap": "Size",
    "log_float_market_cap": "Size",
    "free_float_market_cap": "Size",
    "float_ratio": "Share Structure",
    "restricted_ratio": "Share Structure",
    "share_change_60d": "Share Structure",
    "price_percentile": "Price",
    "raw_close": "Price",
    "log_price": "Price",
    "low_price": "Price",
    "listing_age": "Risk Filter",
    "recent_missing_ratio": "Risk Filter",
    "suspension_days_250": "Risk Filter",
    "suspension_days_60": "Risk Filter",
    "days_since_resume": "Risk Filter",
}


def factor_family(factor_id: str, category: str | None = None) -> str:
    """Map a registered factor to one of the governance groups."""
    fid = str(factor_id)
    if fid in _FAMILY_OVERRIDES:
        return _FAMILY_OVERRIDES[fid]
    if fid.startswith("momentum_"):
        return "Momentum"
    if fid.startswith("reversal_"):
        return "Reversal"
    if fid.startswith("volatility_") or fid.startswith("downside_volatility") or fid.startswith("upside_volatility"):
        return "Volatility"
    if fid.startswith("amount_") or fid.startswith("amihud_") or fid.startswith("turnover_") or fid.startswith("volume_mean") or fid.startswith("zero_volume"):
        return "Liquidity"
    if fid.startswith("volume_"):
        return "Volume"
    if fid.startswith("price_volume") or fid in {"close_location_value", "intraday_return", "overnight_return", "return_volume_corr_20", "price_amount_corr_20"}:
        return "Price-Volume"
    if fid.startswith("ma_bias") or fid in {"rsi_14", "atr_14", "bollinger_position_20", "high_low_range_20"}:
        return "Technical"
    if fid in {"amplitude_20", "max_drawdown_20", "max_drawdown_60"}:
        return "Volatility"
    if category == "risk":
        return "Risk Filter"
    if category in {"market_cap"}:
        return "Size"
    if category in {"liquidity"}:
        return "Liquidity"
    if category in {"momentum_reversal"}:
        return "Momentum"
    if category in {"volatility"}:
        return "Volatility"
    if category in {"technical"}:
        return "Technical"
    if category in {"price_volume"}:
        return "Price-Volume"
    if category in {"volume"}:
        return "Volume"
    if category in {"price"}:
        return "Price"
    if category in {"share_structure"}:
        return "Share Structure"
    return category or "Other"


def _base_name(factor_id: str) -> str:
    return _WINDOW_SUFFIX.sub("", str(factor_id))


def _clusters_from_corr(corr: np.ndarray, names: list[str], threshold: float) -> list[list[str]]:
    """Greedy complete-linkage clustering on |correlation| >= threshold."""
    k = len(names)
    parent = list(range(k))

    def find(a: int) -> int:
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    for i in range(k):
        for j in range(i + 1, k):
            c = corr[i, j]
            if np.isfinite(c) and abs(c) >= threshold:
                # complete-linkage check: every pair across the two clusters must be >= threshold
                ci = [x for x in range(k) if find(x) == find(i)]
                cj = [x for x in range(k) if find(x) == find(j)]
                ok = True
                for a in ci:
                    for b in cj:
                        cab = corr[a, b]
                        if not np.isfinite(cab) or abs(cab) < threshold:
                            ok = False
                            break
                    if not ok:
                        break
                if ok:
                    parent[find(j)] = find(i)
    clusters: dict[int, list[str]] = defaultdict(list)
    for i in range(k):
        clusters[find(i)].append(names[i])
    return [sorted(v) for v in clusters.values()]


class FactorSelector:
    """Select/deduplicate/direct factors using training-window data only."""

    def select(
        self,
        dataset: AlphaDataset,
        candidates: list[str],
        train_idx: np.ndarray,
        config: FactorSelectorConfig | None = None,
        *,
        label_cutoff_row: int | None = None,
        ic_series_precomputed: dict[str, list[tuple[int, float]]] | None = None,
    ) -> FactorSelectorResult:
        cfg = config or FactorSelectorConfig(horizon=dataset.horizon)
        train_idx = np.asarray(train_idx, dtype=np.int64)
        if len(train_idx) == 0:
            return FactorSelectorResult(
                selected=[],
                directions={},
                diagnostics={"error": "empty training window"},
                config=cfg.to_dict(),
            )
        cutoff = (
            int(label_cutoff_row)
            if label_cutoff_row is not None
            else int(dataset.rows[train_idx].max())
        )
        used = realized_indices_for_as_of(
            dataset, int(train_idx.max()), train_idx, label_cutoff_row=cutoff
        )
        used = np.sort(used)
        metrics: dict[str, dict[str, Any]] = {}
        ic_series_map: dict[str, list[tuple[int, float]]] = {}
        pvals: list[float | None] = []
        for f in candidates:
            mat = dataset.features.get(f)
            if mat is None:
                metrics[f] = {"rejected": ["missing_feature"]}
                pvals.append(None)
                continue
            elig = dataset.eligible[train_idx]
            finite = np.isfinite(mat[train_idx]) & elig
            denom = int(elig.sum())
            cov = float(finite.sum() / denom) if denom else 0.0
            # per-date coverage dispersion and tail coverage by market cap if present
            daily_cov = []
            for i in train_idx:
                ii = int(i)
                e = int(dataset.eligible[ii].sum())
                if e > 0:
                    daily_cov.append(float((np.isfinite(mat[ii]) & dataset.eligible[ii]).sum() / e))
            daily_cov_arr = np.array(daily_cov) if daily_cov else np.array([0.0])
            if ic_series_precomputed is not None and f in ic_series_precomputed:
                used_set = set(int(i) for i in used)
                s = [
                    (int(i), float(v))
                    for i, v in ic_series_precomputed.get(f, [])
                    if int(i) in used_set and v is not None and math.isfinite(float(v))
                ]
            else:
                s = ic_series_for_factor(
                    dataset, f, used, min_names=cfg.min_names_per_date
                )
            ic_series_map[f] = s
            vals = np.array([v for _, v in s], dtype=np.float64)
            if len(vals) >= 2:
                mean = float(vals.mean())
                sd = float(vals.std(ddof=1))
                icir = mean / sd if sd > 0 else 0.0
                t, p = hac_t_and_p(vals.tolist(), max(int(dataset.horizon) - 1, 0))
            elif len(vals) == 1:
                mean, sd, icir, t, p = float(vals[0]), None, None, None, None
            else:
                mean, sd, icir, t, p = None, None, None, None, None
            # yearly stability
            years: dict[int, list[float]] = defaultdict(list)
            for idx_i, v in s:
                years[dataset.dates[int(idx_i)].year].append(float(v))
            yr_sign = [
                (1 if float(np.mean(vs)) >= 0 else -1)
                for vs in years.values()
                if len(vs) >= 1
            ]
            sign_main = 1 if (mean is not None and mean >= 0) else -1
            stability = (
                float(sum(1 for x in yr_sign if x == sign_main) / len(yr_sign))
                if yr_sign
                else None
            )
            # rank turnover proxy: |rank correlation| of factor across consecutive dates
            turnaround = _factor_turnover(dataset, mat, train_idx[: min(len(train_idx), 60)])
            # extreme tail coverage by market cap (if cap available)
            tail_cov = None
            cap_key = "log_market_cap" if "log_market_cap" in dataset.features else (
                "float_market_cap" if "float_market_cap" in dataset.features else None
            )
            if cap_key is not None:
                cap = dataset.features[cap_key]
                bot_c = []
                top_c = []
                for i in train_idx[:: max(1, len(train_idx) // 40)]:
                    ii = int(i)
                    e = dataset.eligible[ii] & np.isfinite(cap[ii])
                    if e.sum() < 50:
                        continue
                    c = cap[ii]
                    thr_lo = np.quantile(c[e], 0.2)
                    thr_hi = np.quantile(c[e], 0.8)
                    mb = e & (c <= thr_lo)
                    mt = e & (c >= thr_hi)
                    if mb.sum():
                        bot_c.append(float(np.isfinite(mat[ii][mb]).mean()))
                    if mt.sum():
                        top_c.append(float(np.isfinite(mat[ii][mt]).mean()))
                if bot_c and top_c:
                    tail_cov = (float(np.mean(bot_c)), float(np.mean(top_c)))
            # industry exposure concentration (variance of industry means) if available
            ind_conc = None
            if dataset.industries is not None:
                inds = dataset.industries
                vals_ind = []
                for i in used[:: max(1, len(used) // 20)] if len(used) else []:
                    ii = int(i)
                    ok = dataset.eligible[ii] & np.isfinite(mat[ii])
                    if ok.sum() < 30:
                        continue
                    codes = inds[ii][ok]
                    for code in np.unique(codes):
                        m = codes == code
                        if m.sum() >= 10:
                            vals_ind.append(float(np.mean(mat[ii][ok][m])))
                if vals_ind:
                    ind_conc = float(np.std(vals_ind))
            pvals.append(p)
            reasons: list[str] = []
            if cov < cfg.min_coverage:
                reasons.append(f"low_coverage:{cov:.3f}<{cfg.min_coverage}")
            if mean is None or len(vals) < cfg.min_obs_dates:
                reasons.append(f"insufficient_ic_dates:{len(vals)}<{cfg.min_obs_dates}")
            else:
                if abs(mean) < cfg.min_abs_rank_ic:
                    reasons.append(f"low_abs_ic:{abs(mean):.4f}<{cfg.min_abs_rank_ic}")
                if icir is not None and cfg.min_abs_icir > 0 and abs(icir) < cfg.min_abs_icir:
                    reasons.append(f"low_abs_icir:{abs(icir):.3f}<{cfg.min_abs_icir}")
                if t is None or abs(t) < cfg.min_abs_t:
                    reasons.append(f"low_abs_t:{t if t is not None else 'None'}<{cfg.min_abs_t}")
            if float(daily_cov_arr.min()) < 0.2 * cfg.min_coverage and cov < cfg.min_coverage:
                reasons.append("data_defect:daily_coverage_collapse")
            if tail_cov is not None and tail_cov[1] > 0 and tail_cov[0] < 0.5 * tail_cov[1]:
                # don't reject solely here; flag extreme tail failure for governance
                reasons.append("extreme_tail_coverage_asymmetry")
            if turnaround is not None and turnaround < 0.10:
                reasons.append("very_high_factor_turnover")
            metrics[f] = {
                "coverage": cov,
                "coverage_daily_min": float(daily_cov_arr.min()),
                "n_ic_dates": int(len(vals)),
                "mean_rank_ic": mean,
                "std_rank_ic": sd,
                "icir": icir,
                "hac_t": t,
                "hac_p": p,
                "direction": sign_main,
                "yearly_stability": stability,
                "yearly_signs": yr_sign,
                "turnover_proxy": turnaround,
                "tail_coverage_bottom20_top20": tail_cov,
                "industry_exposure_dispersion": ind_conc,
                "reasons": reasons,
                "family": dataset.factor_families.get(f) or factor_family(f),
                "base_name": _base_name(f),
            }
        # BH-FDR q values
        qvals = _bh_fdr(pvals)
        for i, f in enumerate(candidates):
            if f in metrics:
                metrics[f]["q_value"] = qvals[i]
                if qvals[i] is not None and qvals[i] > cfg.fdr_alpha and not any(
                    r.startswith("low_") or r.startswith("insufficient") for r in metrics[f].get("reasons", [])
                ):
                    metrics[f].setdefault("reasons", []).append(
                        f"fdr_q:{qvals[i]:.3f}>{cfg.fdr_alpha}"
                    )
        # candidate pass set
        eligible_factors = [
            f
            for f in candidates
            if f in metrics and not metrics[f].get("reasons")
        ]
        rejected: dict[str, list[str]] = {
            f: list(metrics[f].get("reasons", []))
            for f in candidates
            if f in metrics and metrics[f].get("reasons")
        }
        # correlation clustering on realized training dates
        corr_ok = eligible_factors if eligible_factors else [f for f in candidates if f in metrics and "missing_feature" not in metrics[f].get("reasons", [])]
        corr = np.full((len(corr_ok), len(corr_ok)), np.nan)
        corr_obs = np.zeros_like(corr, dtype=np.int64)
        if corr_ok:
            use_corr_dates = (
                used[-min(len(used), int(cfg.corr_max_dates)):]
                if len(used)
                else train_idx[-min(len(train_idx), int(cfg.corr_max_dates)):]
            )
            corr, corr_obs = compute_factor_correlations(
                dataset, corr_ok, use_corr_dates, min_names=cfg.min_names_per_date
            )
        # duplicate / opposite diagnostics
        high_corr_pairs = []
        opposite_pairs = []
        for i in range(len(corr_ok)):
            for j in range(i + 1, len(corr_ok)):
                c = corr[i, j]
                if not np.isfinite(c):
                    continue
                if c >= 0.95:
                    high_corr_pairs.append({"a": corr_ok[i], "b": corr_ok[j], "corr": float(c)})
                if c <= -0.95:
                    opposite_pairs.append({"a": corr_ok[i], "b": corr_ok[j], "corr": float(c)})
        # same-formula different-window groups
        base_groups: dict[str, list[str]] = defaultdict(list)
        for f in corr_ok:
            base_groups[_base_name(f)].append(f)
        same_formula = {k: v for k, v in base_groups.items() if len(v) > 1}
        clusters = _clusters_from_corr(corr, corr_ok, cfg.max_corr) if corr_ok else []
        # cluster representative & rejection
        score_of = {
            f: abs(float(metrics[f]["icir"])) if metrics[f].get("icir") is not None else 0.0
            for f in corr_ok
        }
        selected_after_cluster: list[str] = []
        cluster_info = []
        for cl in clusters:
            rep = max(cl, key=lambda f: (score_of.get(f, 0.0), abs(float(metrics[f].get("mean_rank_ic") or 0.0)), f))
            cluster_info.append({"members": cl, "representative": rep})
            selected_after_cluster.append(rep)
            for m in cl:
                if m != rep:
                    rejected.setdefault(m, []).append(f"duplicate_cluster:{rep}")
        # same-base dedupe (keep best within base-name group across families)
        if cfg.dedupe_same_base:
            keep2 = []
            seen_base: dict[str, str] = {}
            for f in sorted(selected_after_cluster, key=lambda x: (-score_of.get(x, 0.0), x)):
                b = _base_name(f)
                if b in seen_base:
                    rejected.setdefault(f, []).append(f"same_formula_different_window:{seen_base[b]}")
                    continue
                seen_base[b] = f
                keep2.append(f)
            selected_after_cluster = keep2
        # family cap: max_per_family
        fam_groups: dict[str, list[str]] = defaultdict(list)
        for f in selected_after_cluster:
            fam_groups[metrics[f]["family"]].append(f)
        selected = []
        for fam, fs in sorted(fam_groups.items()):
            fs_sorted = sorted(fs, key=lambda x: (-score_of.get(x, 0.0), x))
            for f in fs_sorted[: max(1, int(cfg.max_per_family))]:
                selected.append(f)
            for f in fs_sorted[max(1, int(cfg.max_per_family)):]:
                rejected.setdefault(f, []).append(f"family_cap:{fam}")
        # order selected by |icir| desc
        selected = sorted(selected, key=lambda x: (-score_of.get(x, 0.0), x))
        # incremental IC vs previously selected factors (training realized dates)
        incremental: dict[str, float | None] = {}
        acc_factors: list[str] = []
        for f in selected:
            if not acc_factors:
                incremental[f] = metrics[f].get("mean_rank_ic")
                acc_factors.append(f)
                continue
            inc = _incremental_ic(dataset, f, acc_factors, used, metrics[f]["direction"])
            incremental[f] = inc
            if (
                inc is not None
                and abs(inc) < cfg.incremental_ic_min
                and cfg.incremental_ic_min > 0
            ):
                rejected.setdefault(f, []).append(f"incremental_ic:{inc:.4f}<{cfg.incremental_ic_min}")
                continue
            acc_factors.append(f)
        selected = [f for f in selected if f in acc_factors]
        for f in selected:
            metrics[f]["incremental_ic"] = incremental.get(f)
        # approximate VIF from correlation matrix among selected
        vif: dict[str, float | None] = {}
        if len(selected) > 1 and corr_ok:
            idxs = [corr_ok.index(f) for f in selected if f in corr_ok]
            sub = corr[np.ix_(idxs, idxs)] if idxs else np.zeros((0, 0))
            if sub.shape[0] == len(selected) and np.isfinite(sub).all():
                try:
                    inv = np.linalg.inv(sub + 1e-6 * np.eye(len(selected)))
                    for f, d in zip(selected, np.diag(inv), strict=True):
                        vif[f] = float(abs(d))
                except np.linalg.LinAlgError:
                    pass
        directions = {f: int(metrics[f]["direction"]) for f in selected}
        abs_ic = np.array([abs(float(metrics[f]["mean_rank_ic"])) for f in selected])
        weights_hint = (
            {f: float(w) for f, w in zip(selected, abs_ic / abs_ic.sum(), strict=True)}
            if len(selected) and abs_ic.sum() > 0
            else {}
        )
        diagnostics = {
            "n_candidates": len(candidates),
            "n_eligible_pass": len(eligible_factors),
            "n_selected": len(selected),
            "train_dates_used": int(len(used)),
            "label_cutoff_row": int(cutoff),
            "metrics": metrics,
            "clusters": cluster_info,
            "high_corr_pairs": high_corr_pairs,
            "opposite_equivalent_pairs": opposite_pairs,
            "same_formula_different_window": same_formula,
            "vif_selected": vif,
            "factor_families": {f: metrics[f]["family"] for f in selected},
            "notes": [
                "All screening statistics/directions/clustering use training-window data only with labels realized by the cut-off row.",
                "Same-base multi-window factors are deduplicated to one representative; family cap prevents implicit over-weight.",
                "Exploratory historical study: 2016-2025 has been viewed; selection is not confirmatory.",
            ],
        }
        return FactorSelectorResult(
            selected=selected,
            directions=directions,
            weights_hint=weights_hint,
            diagnostics=diagnostics,
            rejected=rejected,
            clusters=[c["members"] for c in cluster_info],
            config=cfg.to_dict(),
        )


def _bh_fdr(pvals: list[float | None]) -> list[float | None]:
    idx = [(i, p) for i, p in enumerate(pvals) if p is not None and math.isfinite(p)]
    if not idx:
        return [None] * len(pvals)
    m = len(idx)
    order = sorted(idx, key=lambda t: t[1])
    q: list[float | None] = [None] * len(pvals)
    prev = 1.0
    for rank in range(m, 0, -1):
        i, p = order[rank - 1]
        val = min(prev, p * m / rank)
        q[i] = float(min(1.0, max(val, 0.0)))
        prev = q[i]
    return q


def _factor_turnover(dataset: AlphaDataset, mat: np.ndarray, idx: np.ndarray) -> float | None:
    """Average absolute rank correlation between consecutive dates (1=stable)."""
    corrs = []
    prev_rank = None
    prev_cols = None
    prev_r = None
    for i in idx:
        ii = int(i)
        v = mat[ii]
        ok = dataset.eligible[ii] & np.isfinite(v)
        if ok.sum() < 30:
            prev_rank = None
            continue
        vals = v[ok].astype(np.float64)
        order = np.argsort(vals, kind="mergesort")
        r = np.empty(len(vals))
        r[order] = np.arange(len(vals))
        r = r / max(len(vals) - 1, 1)
        cols = np.flatnonzero(ok)
        if prev_rank is not None and prev_cols is not None and prev_r is not None:
            common = np.intersect1d(cols, prev_cols)
            if len(common) >= 30:
                a = np.interp(common, prev_cols, prev_r)
                b = np.interp(common, cols, r)
                if np.std(a) > 0 and np.std(b) > 0:
                    c = float(np.corrcoef(a, b)[0, 1])
                    if np.isfinite(c):
                        corrs.append(abs(c))
        prev_rank = r
        prev_cols = cols
        prev_r = r
    if not corrs:
        return None
    return float(np.mean(corrs))


def _incremental_ic(
    dataset: AlphaDataset,
    factor: str,
    selected_so_far: list[str],
    indices: np.ndarray,
    direction: int,
) -> float | None:
    mat = dataset.features.get(factor)
    if mat is None or len(indices) == 0:
        return None
    ics = []
    idx_list = np.asarray(indices, dtype=np.int64)
    if len(idx_list) > 40:
        step = max(1, len(idx_list) // 40)
        idx_list = idx_list[::step]
    for i in idx_list:
        ii = int(i)
        elig = dataset.eligible[ii] & np.isfinite(mat[ii])
        y = dataset.forward_return[ii]
        ok = elig & np.isfinite(y)
        if ok.sum() < 40:
            continue
        z, _ = cross_sectional_transform(mat[ii], elig, method="zscore")
        x_cols = []
        for sf in selected_so_far:
            sm = dataset.features.get(sf)
            if sm is None:
                x_cols.append(np.zeros(dataset.n_syms))
                continue
            zs, _ = cross_sectional_transform(sm[ii], elig, method="zscore")
            x_cols.append(np.nan_to_num(zs, nan=0.0))
        X = np.column_stack([np.ones(ok.sum())] + [c[ok] for c in x_cols])
        yv = z[ok]
        try:
            beta, *_ = np.linalg.lstsq(X, yv, rcond=None)
            resid = yv - X @ beta
        except np.linalg.LinAlgError:
            resid = yv
        from quantlab.alpha.weighting import _rank01

        a = _rank01(direction * resid)
        b = _rank01(y[ok].astype(np.float64))
        if np.std(a) > 0 and np.std(b) > 0:
            c = float(np.corrcoef(a, b)[0, 1])
            if np.isfinite(c):
                ics.append(c)
    if not ics:
        return None
    return float(np.mean(ics))
