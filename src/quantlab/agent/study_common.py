"""Shared data/factor/engine utilities for Phase 4 real studies (001/002).

Reuses Phase 3.5 weekly factor cache & PIT risk cache (data version
``dv_2718f96460ed``), the Phase 2/3 portfolio engine through BatchContext, and
the phase 3.3 base configuration.  No raw warehouse data is modified.
"""

from __future__ import annotations

import contextlib
import datetime as dt
import hashlib
import json
import math
import time
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.data.remediation import load_overlay
from quantlab.experiments.batch import BatchContext
from quantlab.experiments.phase33 import _base, load_phase33_config
from quantlab.storage.store import DataStore

OVERLAY_REL = "research/phase3_5/remediation/float_shares_remediated.parquet"
FACTOR_CACHE_REL = "research/phase3_5/factor_cache"
RISK_CACHE_REL = "research/phase3_5/risk_cache"


def clean(obj: Any) -> Any:
    if isinstance(obj, float):
        return obj if math.isfinite(obj) else None
    if isinstance(obj, (np.floating,)):
        v = float(obj)
        return v if math.isfinite(v) else None
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, np.ndarray):
        return [clean(v) for v in obj.tolist()]
    if isinstance(obj, dict):
        return {str(k): clean(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [clean(v) for v in obj]
    if isinstance(obj, (dt.date, dt.datetime)):
        return obj.isoformat()
    if isinstance(obj, Path):
        return str(obj)
    return obj


def write_json(path: Path | str, payload: Any) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(clean(payload), ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(p)


def read_json(path: Path | str) -> dict[str, Any] | None:
    p = Path(path)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return None


def artifacts_root(store: DataStore) -> Path:
    return Path(store.settings.artifacts_dir)


def study_out_dir(store: DataStore, research_id: str) -> Path:
    out = artifacts_root(store) / "research" / "phase4" / research_id
    out.mkdir(parents=True, exist_ok=True)
    return out


# ------------------------------------------------------------- factor cache
class WeeklyCache:
    """Phase 3.5 weekly factor cache (511 signal dates x 5,565 SH/SZ symbols)."""

    def __init__(self, store: DataStore):
        self.store = store
        self.base = artifacts_root(store) / FACTOR_CACHE_REL
        self.risk_base = artifacts_root(store) / RISK_CACHE_REL
        idx = read_json(self.base / "index.json")
        if idx is None:
            raise FileNotFoundError(f"factor cache index missing under {self.base}")
        self.dates_iso: list[str] = [str(d) for d in idx["dates"]]
        self.dates: list[dt.date] = [dt.date.fromisoformat(d) for d in self.dates_iso]
        self.rows: np.ndarray = np.asarray(idx["rows"], dtype=np.int64)
        self.factor_names: list[str] = sorted(idx.get("factors") or [])
        self.symbols: list[str] = list(np.load(self.base / "symbols.npy", allow_pickle=True).tolist())
        self._factors: dict[str, np.ndarray] = {}
        elig_path = self.risk_base / "dataset_eligible.npy"
        self.elig = np.load(elig_path).astype(bool) if elig_path.exists() else np.load(self.base / "weekly_eligibility.npy").astype(bool) if (self.base / "weekly_eligibility.npy").exists() else None
        self.fwd: dict[int, np.ndarray] = {}
        self._meta: dict[str, Any] | None = None

    @property
    def n_dates(self) -> int:
        return len(self.dates)

    @property
    def n_syms(self) -> int:
        return len(self.symbols)

    def factor(self, name: str) -> np.ndarray:
        if name not in self._factors:
            p = self.base / f"{name}.npy"
            if not p.exists():
                raise KeyError(f"factor {name} not in weekly cache; available={len(self.factor_names)}")
            arr = np.load(p).astype(np.float64)
            if arr.shape != (self.n_dates, self.n_syms):
                raise ValueError(f"factor cache shape mismatch for {name}: {arr.shape}")
            self._factors[name] = arr
        return self._factors[name]

    def forward(self, horizon: int) -> np.ndarray:
        if horizon not in self.fwd:
            p = self.base / f"weekly_fwd_h{horizon}.npy"
            if not p.exists():
                raise KeyError(f"weekly forward return cache h={horizon} missing ({p})")
            self.fwd[horizon] = np.load(p).astype(np.float64)
        return self.fwd[horizon]

    def eligibility(self) -> np.ndarray:
        if self.elig is None:
            fwd = self.forward(5)
            elig = np.isfinite(self.factor("amount_mean_20")) & np.isfinite(fwd)
            self.elig = elig
        return self.elig

    def industry(self) -> tuple[np.ndarray, list[str]]:
        """Return [n_dates, n_syms, n_industries] PIT one-hot industry exposure and labels."""
        if self._meta is None:
            self._meta = read_json(self.risk_base / "meta.json") or {}
        ind_p = self.risk_base / "industry.npy"
        if ind_p.exists():
            arr = np.load(ind_p).astype(np.float64)
            labels = list((self._meta or {}).get("industry_names") or [])
            if arr.shape[:2] == (self.n_dates, self.n_syms) and len(labels) == arr.shape[2]:
                return arr, labels
        return np.zeros((self.n_dates, self.n_syms, 0), dtype=np.float64), []

    def date_index_map(self) -> dict[str, int]:
        return {d: i for i, d in enumerate(self.dates_iso)}


def load_weekly_cache(store: DataStore) -> WeeklyCache:
    return WeeklyCache(store)


def window_mask(cache: WeeklyCache, start: dt.date | None, end: dt.date | None, *, execution_start: dt.date | None = None) -> np.ndarray:
    out = np.ones(cache.n_dates, dtype=bool)
    if start is not None:
        out &= np.array([d >= start for d in cache.dates])
    if end is not None:
        out &= np.array([d <= end for d in cache.dates])
    if execution_start is not None:
        # weekly signal date must produce execution date >= execution_start: signal >= previous trading day
        out &= np.array([d >= execution_start for d in cache.dates])
    return out


# --------------------------------------------------------- factor analytics
def rank01(x: np.ndarray) -> np.ndarray:
    n = len(x)
    if n == 0:
        return np.array([], dtype=np.float64)
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(n, dtype=np.float64)
    ranks[order] = np.arange(n, dtype=np.float64)
    # average ties
    sx = x[order]
    i = 0
    while i < n:
        j = i + 1
        while j < n and sx[j] == sx[i]:
            j += 1
        if j - i > 1:
            ranks[order[i:j]] = 0.5 * (i + j - 1)
        i = j
    return ranks / max(n - 1, 1)


def rank_ic_series(factor: np.ndarray, fwd: np.ndarray, elig: np.ndarray, mask_dates: np.ndarray, min_names: int = 30) -> dict[str, Any]:
    vals = []
    dates = []
    n_names = []
    for i in range(factor.shape[0]):
        if not mask_dates[i]:
            continue
        ok = elig[i] & np.isfinite(factor[i]) & np.isfinite(fwd[i])
        if ok.sum() < min_names:
            continue
        a = rank01(factor[i][ok])
        b = rank01(fwd[i][ok])
        if np.std(a) <= 0 or np.std(b) <= 0:
            continue
        c = float(np.corrcoef(a, b)[0, 1])
        if math.isfinite(c):
            vals.append(c)
            dates.append(i)
            n_names.append(int(ok.sum()))
    arr = np.asarray(vals, dtype=np.float64)
    out: dict[str, Any] = {
        "n_dates": len(vals),
        "mean_rank_ic": float(np.mean(arr)) if len(arr) else None,
        "std_rank_ic": float(np.std(arr, ddof=1)) if len(arr) > 1 else None,
        "icir_weekly": float(np.mean(arr) / np.std(arr, ddof=1)) if len(arr) > 1 and np.std(arr, ddof=1) > 0 else None,
        "positive_rate": float(np.mean(arr > 0)) if len(arr) else None,
        "mean_names": float(np.mean(n_names)) if n_names else None,
    }
    out.update(hac_t(series=arr, lag=4))
    return out, dates, arr


def hac_t(series: np.ndarray, lag: int = 4, values: np.ndarray | None = None) -> dict[str, Any]:
    x = np.asarray(series, dtype=np.float64)
    if values is None:
        x = x[np.isfinite(x)]
        values = x
    else:
        ok = np.isfinite(x) & np.isfinite(values)
        x = x[ok]
        values = values[ok]
    n = len(x)
    if n < 3:
        return {"n": int(n), "mean": float(np.mean(x)) if n else None, "hac_t": None, "hac_p_approx": None}
    xc = x - np.mean(x)
    gamma0 = float(np.dot(xc, xc) / n)
    lrv = gamma0
    for L in range(1, min(lag, n - 1) + 1):
        w = 1.0 - L / (lag + 1.0)
        g = float(np.dot(xc[L:], xc[:-L]) / n)
        lrv += 2.0 * w * g
    se = math.sqrt(max(lrv, 0.0) / n)
    mean = float(np.mean(x))
    t = mean / se if se > 0 else None
    p = None
    if t is not None:
        from math import erf

        p = float(2.0 * (1.0 - 0.5 * (1.0 + erf(abs(t) / math.sqrt(2.0)))))
    return {"n": int(n), "mean": mean, "hac_t": t, "hac_p_approx": p}


_QUANTILE_SIGNAL_SPACING_DAYS = {"daily": 1, "biweekly": 10, "weekly": 5, "monthly": 21}


def quantile_analysis(
    factor: np.ndarray,
    fwd: np.ndarray,
    elig: np.ndarray,
    mask_dates: np.ndarray,
    *,
    n_groups: int = 10,
    min_names: int = 50,
    direction_low_first: bool = True,
    horizon_days: int | None = None,
    frequency: str = "weekly",
    signal_spacing_days: int | None = None,
) -> dict[str, Any]:
    """Cross-sectional quantile group forward-return statistics (execution-aware).

    ``fwd`` must be the execution-aware forward return for ``horizon_days``
    trading days at signal dates spaced ``signal_spacing_days`` apart.  When
    ``horizon_days != signal_spacing_days`` the per-signal-date forward returns
    overlap or are sampled at a different period; level metrics (compounding,
    annualized return, Sharpe, MDD) are then reported on a clearly labelled
    non-overlapping horizon-aligned sample (every ``ceil(horizon/spacing)``
    signal date) and are NEVER presented as weekly portfolio returns.  The
    top-minus-bottom spread HAC t always uses the overlapping series with an
    overlap-aware HAC lag (max(4, ceil(horizon/spacing))).
    """
    spacing = int(signal_spacing_days) if signal_spacing_days else int(
        _QUANTILE_SIGNAL_SPACING_DAYS.get(str(frequency).lower(), 5)
    )
    horizon = int(horizon_days) if horizon_days is not None else spacing
    overlapping = horizon > spacing
    mismatch = horizon != spacing
    group_returns: list[list[float]] = [[] for _ in range(n_groups)]
    valid_rows: list[int] = []
    date_group_means: list[list[float | None]] = []
    mono_dates: list[float] = []
    for i in range(factor.shape[0]):
        if not mask_dates[i]:
            continue
        ok = elig[i] & np.isfinite(factor[i]) & np.isfinite(fwd[i])
        if ok.sum() < min_names:
            continue
        fv = factor[i][ok]
        rv = fwd[i][ok]
        order = np.argsort(fv, kind="mergesort")
        n = len(order)
        edges = [int(math.floor(k * n / n_groups)) for k in range(n_groups + 1)]
        means: list[float | None] = []
        for g in range(n_groups):
            idx = order[edges[g] : edges[g + 1]]
            if len(idx) == 0:
                means.append(None)
                continue
            m = float(np.mean(rv[idx]))
            means.append(m)
            group_returns[g].append(m)
        valid_rows.append(int(i))
        date_group_means.append(means)
        okm = [m for m in means if m is not None and math.isfinite(m)]
        if len(okm) >= 3:
            a = rank01(np.arange(len(means), dtype=np.float64))
            mm = np.array([np.nan if m is None else m for m in means], dtype=np.float64)
            good = np.isfinite(mm)
            if good.sum() >= 3 and np.std(mm[good]) > 0:
                mono_dates.append(float(np.corrcoef(a[good], rank01(mm[good]))[0, 1]))
    # overlapping per-signal-date means (the raw forward-return statistic at signal dates)
    overlapping_means = [float(np.mean(g)) if g else None for g in group_returns]
    # non-overlapping horizon-aligned period series for level metrics when horizon != spacing
    if mismatch:
        if overlapping:
            stride = max(1, int(math.ceil(horizon / spacing)))
            picked: list[int] = []
            last_row: int | None = None
            for pos, row_i in enumerate(valid_rows):
                if last_row is None or row_i - last_row >= stride:
                    picked.append(pos)
                    last_row = row_i
            period_series: list[list[float]] = []
            for g in range(n_groups):
                ser: list[float] = []
                for pos in picked:
                    m = date_group_means[pos][g]
                    if m is not None and math.isfinite(m):
                        ser.append(float(m))
                period_series.append(ser)
            periods_per_year = 252.0 / float(max(horizon, 1))
            basis = "non_overlapping_horizon_aligned_periods"
        else:
            stride = 1
            period_series = group_returns
            periods_per_year = 252.0 / float(max(spacing, 1))
            basis = "forward_returns_sampled_at_signal_dates"
    else:
        stride = 1
        period_series = group_returns
        # Frequency-aware annualization when horizon == signal spacing: keep the
        # historical 52-period convention for weekly signals and use trading-day
        # spacing otherwise (daily h=1 -> 252, monthly spacing 21 -> 12, ...).
        if str(frequency).lower() == "weekly":
            periods_per_year = 52.0
        else:
            periods_per_year = 252.0 / float(max(spacing, 1))
        basis = "signal_rebalance_periods"
    period_means = [float(np.mean(g)) if g else None for g in period_series]
    cum = [float(np.prod([1.0 + r for r in g]) - 1.0) if g else None for g in period_series]
    ann = []
    sharpe = []
    mdd = []
    for g in period_series:
        if len(g) > 2:
            arr = np.asarray(g, dtype=np.float64)
            nav = np.cumprod(1.0 + arr)
            nav_full = np.r_[1.0, nav]
            peak_full = np.maximum.accumulate(nav_full)
            mdd.append(float(np.min(nav_full / peak_full - 1.0)))
            ann.append(float((nav[-1]) ** (periods_per_year / len(arr)) - 1.0) if nav[-1] > 0 else -1.0)
            sd = float(np.std(arr, ddof=1))
            sharpe.append(float(np.mean(arr) / sd * math.sqrt(periods_per_year)) if sd > 0 else None)
        else:
            ann.append(None)
            sharpe.append(None)
            mdd.append(None)
    top_bottom = None
    hac_lag = max(4, int(math.ceil(horizon / max(spacing, 1))))
    if group_returns[0] and group_returns[-1] and len(group_returns[0]) == len(group_returns[-1]):
        diff = np.asarray(group_returns[0]) - np.asarray(group_returns[-1])  # low minus high if low first
        tb = hac_t(diff, lag=hac_lag)
        top_bottom = {
            "series": "group_1_minus_group_last_overlapping_forward_returns",
            "mean_weekly": tb.get("mean") if not mismatch else None,
            "mean_forward_return_overlapping": tb.get("mean"),
            "hac_t": tb.get("hac_t"),
            "hac_p_approx": tb.get("hac_p_approx"),
            "n": tb.get("n"),
            "horizon_days": horizon,
            "signal_spacing_days": spacing,
            "overlap_aware_hac_lag": hac_lag,
            "note": (
                f"mean of overlapping {horizon}d forward-return spread at {frequency} signal dates; "
                f"HAC t uses overlap-aware lag {hac_lag}"
            ),
        }
    if mismatch:
        if overlapping:
            note = (
                f"Theoretical frictionless equal-weight group forward-return statistics using execution-aware next-open "
                f"{horizon}d forward returns evaluated at {frequency} signal dates (spacing {spacing} trading days). "
                f"The {horizon}d forward returns OVERLAP across signal dates and are NOT weekly portfolio returns. "
                f"group_mean_overlapping_forward_return / group_1_minus_last use the overlapping series (HAC lag {hac_lag}); "
                f"group_mean_period_return / group_cumulative_theoretical_return / group_annualized_return / group_sharpe / "
                f"group_max_drawdown use non-overlapping horizon-aligned periods sampled every {stride} signal dates "
                f"(~{horizon} trading days), annualized with {periods_per_year:.1f} periods/year; no costs/lots; "
                f"not a tradable portfolio return series."
            )
            overlap_warning = (
                f"horizon_days={horizon} > signal_spacing_days={spacing}: overlapping forward returns; level metrics "
                f"compounded/annualized on a non-overlapping horizon-aligned sample (not weekly portfolio returns)"
            )
        else:
            note = (
                f"Theoretical frictionless equal-weight group forward-return statistics using execution-aware next-open "
                f"{horizon}d forward returns sampled at {frequency} signal dates (spacing {spacing} trading days); "
                f"no costs/lots; sampled forward returns, not a continuously invested portfolio."
            )
            overlap_warning = (
                f"horizon_days={horizon} != signal_spacing_days={spacing}: forward returns sampled at signal dates "
                f"(not weekly portfolio returns); level metrics annualized with {periods_per_year:.1f} periods/year"
            )
    else:
        note = (
            f"Theoretical frictionless equal-weight group portfolios rebalanced {frequency} using execution-aware "
            f"next-open {horizon}d forward returns; no costs/lots."
        )
        overlap_warning = None
    return {
        "n_groups": n_groups,
        "direction": "ascending factor (group 1 = lowest factor value)" if direction_low_first else "descending",
        "horizon_days": horizon,
        "signal_spacing_days": spacing,
        "frequency": frequency,
        "overlapping_forward_returns": bool(overlapping),
        "non_overlap_stride_signal_dates": int(stride),
        "periods_per_year": float(periods_per_year),
        "metrics_basis": basis,
        "overlap_warning": overlap_warning,
        "group_mean_weekly_return": period_means if not mismatch else None,
        "group_mean_period_return": period_means,
        "group_mean_overlapping_forward_return": overlapping_means if mismatch else period_means,
        "group_cumulative_theoretical_return": cum,
        "group_annualized_return": ann,
        "group_sharpe": sharpe,
        "group_max_drawdown": mdd,
        "group_1_minus_last": top_bottom,
        "monotonicity_spearman_mean": float(np.mean(mono_dates)) if mono_dates else None,
        "monotonicity_positive_rate": float(np.mean(np.array(mono_dates) > 0)) if mono_dates else None,
        "n_obs_dates": int(sum(1 for g in group_returns if g)),
        "n_non_overlap_periods": int(sum(1 for g in period_series if g)),
        "note": note,
    }


def neutralize_matrix(
    cache: WeeklyCache,
    factor_name: str,
    exposure_names: tuple[str, ...],
    *,
    include_industry: bool = False,
    use_rank: bool = True,
    mask_dates: np.ndarray | None = None,
    min_names: int = 50,
) -> tuple[np.ndarray, dict[str, Any]]:
    """Cross-sectional per-date residualization (then-known factors only)."""
    f = cache.factor(factor_name)
    elig = cache.eligibility()
    exps = [cache.factor(n) for n in exposure_names if n]
    ind, ind_labels = cache.industry() if include_industry else (None, [])
    out = np.full_like(f, np.nan, dtype=np.float64)
    n_used = []
    n_total = 0
    if mask_dates is None:
        mask_dates = np.ones(cache.n_dates, dtype=bool)
    for i in range(cache.n_dates):
        ok = elig[i] & np.isfinite(f[i])
        int(ok.sum())
        for e in exps:
            ok &= np.isfinite(e[i])
        cols = [f[i]]
        for e in exps:
            cols.append(e[i])
        if include_industry and ind is not None and ind.shape[2] > 0:
            for k in range(ind.shape[2]):
                cols.append(ind[i, :, k].astype(np.float64))
        if ok.sum() < min_names:
            continue
        n_total += int(ok.sum())
        y = rank01(f[i][ok]) if use_rank else f[i][ok]
        x_parts = []
        for c in cols[1:]:
            v = c[ok]
            if use_rank:
                v = rank01(v) if np.std(v) > 0 else np.zeros_like(v)
            x_parts.append(v)
        X = np.column_stack(x_parts) if x_parts else np.zeros((ok.sum(), 0))
        X = np.column_stack([np.ones(ok.sum()), X])
        # drop zero-variance columns to avoid singularities
        keep = [0]
        for j in range(1, X.shape[1]):
            if np.std(X[:, j]) > 1e-12:
                keep.append(j)
        X = X[:, keep]
        beta, *_ = np.linalg.lstsq(X, y, rcond=None)
        resid = y - X @ beta
        n_used.append(int(ok.sum()))
        # store residual scaled back into factor units ordering
        if use_rank:
            out[i][ok] = resid * 100.0
        else:
            out[i][ok] = resid
    stats = {
        "factor": factor_name,
        "exposures": list(exposure_names),
        "include_industry": bool(include_industry),
        "industry_columns": len(ind_labels) if include_industry else 0,
        "method": "per-date cross-sectional rank-OLS residualization (then-known data)" if use_rank else "per-date OLS",
        "n_dates": int(len(n_used)),
        "mean_valid_names": float(np.mean(n_used)) if n_used else None,
        "min_valid_names": int(np.min(n_used)) if n_used else None,
        "max_valid_names": int(np.max(n_used)) if n_used else None,
        "coverage_rows": int(n_total),
        "note": "Every cross-section uses only same-date factor values (trailing windows) and PIT industry snapshot; no full-sample fit.",
    }
    return out, stats


def override_panel(cache: WeeklyCache, matrix: np.ndarray, *, mask_dates: np.ndarray | None = None) -> pl.DataFrame:
    frames = []
    for i, d in enumerate(cache.dates):
        if mask_dates is not None and not mask_dates[i]:
            continue
        row = matrix[i]
        ok = np.isfinite(row)
        cols = np.flatnonzero(ok)
        if len(cols) == 0:
            continue
        frames.append(
            pl.DataFrame(
                {
                    "symbol": [cache.symbols[j] for j in cols],
                    "date": [d] * len(cols),
                    "factor_value": row[cols].astype(np.float64),
                }
            )
        )
    if not frames:
        return pl.DataFrame(schema={"symbol": pl.String, "date": pl.Date, "factor_value": pl.Float64})
    return pl.concat(frames).sort(["date", "symbol"])


# --------------------------------------------------------------- engine runs
class StudyEngine:
    """Cached BatchContext + checkpointed engine runs for one study."""

    def __init__(self, store: DataStore, out_dir: Path):
        self.store = store
        self.out_dir = Path(out_dir)
        self.runs_dir = self.out_dir / "runs"
        self.runs_dir.mkdir(parents=True, exist_ok=True)
        self._ctx: BatchContext | None = None
        self._exp: dict[str, Any] | None = None
        self._input_hash: str | None = None

    @property
    def exp(self) -> dict[str, Any]:
        if self._exp is None:
            self._exp = load_phase33_config()
        return self._exp

    def ctx(self) -> BatchContext:
        if self._ctx is None:
            overlay_path = artifacts_root(self.store) / OVERLAY_REL
            overlay = load_overlay(overlay_path) if overlay_path.exists() else None
            self._ctx = BatchContext(
                self.store,
                start_date=dt.date(2016, 1, 1),
                end_date=dt.date(2025, 12, 31),
                warmup_calendar_days=250,
                benchmark_index="000905",
                float_shares_overlay=overlay,
            )
        return self._ctx

    def reset_ctx(self) -> None:
        self._ctx = None
        self._input_hash = None

    def input_hash(self) -> str | None:
        if self._input_hash is None:
            try:
                from quantlab.portfolio.runner import _input_hash_portfolio

                self._input_hash = str(_input_hash_portfolio(self.ctx().inputs))
            except Exception:  # noqa: BLE001
                self._input_hash = None
        return self._input_hash

    def make_config(self, overrides: dict[str, Any]):
        return _base(self.exp, **overrides)

    def code_fingerprint(self) -> str:
        from quantlab.agent.codefp import engine_code_fingerprint

        return engine_code_fingerprint()

    def run(
        self,
        run_id: str,
        overrides: dict[str, Any],
        *,
        override_panel: pl.DataFrame | None = None,
        override_id: str = "",
        force: bool = False,
        extra: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        rec_path = self.runs_dir / f"{run_id}.json"
        nav_path = self.runs_dir / f"{run_id}.parquet"
        cfg = self.make_config(overrides)
        dv = self.ctx().data_version
        ovh = ""
        if override_panel is not None:
            canon = override_panel.select(
                pl.col("symbol").cast(pl.String),
                pl.col("date").cast(pl.Date),
                pl.col("factor_value").cast(pl.Float64),
            ).sort(["symbol", "date"])
            h = hashlib.sha256()
            h.update(str(canon.height).encode("utf-8"))
            if canon.height:
                h.update(canon.hash_rows(seed=0).to_numpy().tobytes())
            ovh = h.hexdigest()[:16]
        code_fp = self.code_fingerprint()
        if not force and rec_path.exists() and nav_path.exists():
            rec = read_json(rec_path)
            if (
                rec
                and rec.get("config_hash") == cfg.config_hash()
                and rec.get("data_version") == dv
                and rec.get("input_hash") == self.input_hash()
                and rec.get("override_hash", "") == ovh
                and rec.get("code_fingerprint") == code_fp
                and rec.get("status") == "ok"
            ):
                return rec
        t0 = time.time()
        try:
            res = self.ctx().run_backtest(
                cfg,
                factor_window_mode="trading_days",
                factor_max_calendar_span=None,
                factor_override_panel=override_panel,
            )
            rec = summarize_result(run_id, cfg, res, data_version=dv, input_hash=self.input_hash(), extra=extra, override_hash=ovh, override_id=override_id)
            rec["code_fingerprint"] = code_fp
            rec["elapsed_seconds"] = round(time.time() - t0, 2)
            rec["status"] = "ok"
            daily = res.daily
            cols = [
                c for c in (
                    "date", "nav", "cash", "position_value", "position_weight", "cash_weight",
                    "n_positions", "benchmark_ew_nav", "benchmark_index_nav", "trade_count",
                    "rejected_order_count", "total_assets", "drawdown", "traded_notional",
                    "commission", "stamp_duty", "transfer_fee", "slippage_cost", "dividend_cash",
                ) if c in daily.columns
            ]
            daily.select(cols).write_parquet(nav_path)
        except Exception as exc:  # noqa: BLE001
            rec = {
                "run_id": run_id, "status": "error", "error": f"{type(exc).__name__}: {exc}",
                "config_hash": cfg.config_hash(), "data_version": dv, "input_hash": self.input_hash(),
                "code_fingerprint": code_fp, "override_hash": ovh,
                "metrics": {}, "period": {"start": str(cfg.start_date), "end": str(cfg.end_date)},
                "elapsed_seconds": round(time.time() - t0, 2),
                **(extra or {}),
            }
        write_json(rec_path, rec)
        return rec


def summarize_result(run_id: str, cfg: Any, res: Any, *, data_version: str | None = None, input_hash: str | None = None, extra: dict[str, Any] | None = None, **kw: Any) -> dict[str, Any]:
    m = res.metrics or {}
    info = res.info or {}
    daily = res.daily
    nav = daily["nav"].to_numpy().astype(np.float64) if daily is not None and daily.height else np.array([])
    dates = daily["date"].to_list() if daily is not None and daily.height else []
    ew = daily["benchmark_ew_nav"].to_numpy().astype(np.float64) if daily is not None and "benchmark_ew_nav" in daily.columns else None
    active = {}
    if len(nav) > 2 and ew is not None and np.all(np.isfinite(ew)) and ew[0] > 0:
        rs = np.diff(nav) / nav[:-1]
        rb = np.diff(ew) / ew[:-1]
        ok = np.isfinite(rs) & np.isfinite(rb)
        if ok.sum() > 5:
            ex = rs[ok] - rb[ok]
            ann_ex = float(np.mean(ex) * 252.0)
            te = float(np.std(ex, ddof=1) * math.sqrt(252.0))
            active = {
                "excess_annualized_vs_ew": ann_ex,
                "tracking_error_vs_ew": te,
                "information_ratio_vs_ew": (ann_ex / te) if te > 0 else None,
                "hit_rate_vs_ew": float(np.mean(ex > 0)),
            }
    yearly: dict[str, float] = {}
    if len(nav) > 2:
        base_val = float(cfg.initial_capital)
        by_year: dict[int, list[float]] = {}
        for d, v in zip(dates, nav, strict=True):
            by_year.setdefault(d.year, []).append(float(v))
        last_prev = base_val
        for y in sorted(by_year):
            vals = by_year[y]
            yearly[str(y)] = float(vals[-1] / last_prev - 1.0)
            last_prev = vals[-1]
    info_keep = {}
    for k in ("selection", "cost_model", "rejected_order_count", "rejection_reasons", "corporate_actions", "execution_capacity", "turnover", "timings", "matched_random"):
        if k in info:
            info_keep[k] = info[k]
    ca = info.get("corporate_actions") or {}
    delist_pnl = None
    if isinstance(ca, dict):
        for key in ("delisting_settlement_realized_pnl", "strategy_delisted_settlement_realized_pnl", "delisting_realized_pnl"):
            if key in ca:
                delist_pnl = ca.get(key)
    avg_cash = float(daily["cash_weight"].mean()) if daily is not None and "cash_weight" in daily.columns else None
    avg_pos = float(daily["n_positions"].mean()) if daily is not None and "n_positions" in daily.columns else None
    exec_cap = info.get("execution_capacity") if isinstance(info.get("execution_capacity"), dict) else {}
    rej = info.get("rejected_order_count")
    if rej is None:
        rej = exec_cap.get("rejected_order_count")
    reasons = info.get("rejection_reasons")
    if reasons is None:
        reasons = exec_cap.get("rejected_by_reason")
    n_trades = m.get("trade_count") or (int(daily["trade_count"].sum()) if daily is not None and "trade_count" in daily.columns else None)
    fill_rate = None
    if n_trades is not None and rej is not None and (n_trades + rej) > 0:
        fill_rate = float(n_trades / (n_trades + rej))
    rec = {
        "run_id": run_id,
        "status": "ok",
        "config_hash": cfg.config_hash(),
        "data_version": data_version or getattr(res, "data_version", None) or ((res.info or {}).get("data_version") if isinstance(res.info, dict) else None),
        "input_hash": input_hash or getattr(res, "input_hash", None) or ((res.info or {}).get("input_hash") if isinstance(res.info, dict) else None),
        "period": {"start": str(cfg.start_date), "end": str(cfg.end_date)},
        "config": {
            "strategy": cfg.strategy, "factor": cfg.factor, "top_n": cfg.top_n, "rebalance": cfg.rebalance,
            "initial_capital": cfg.initial_capital, "cost_multiplier": cfg.cost_multiplier,
            "top_percentile": cfg.top_percentile, "board_lot_rules": cfg.board_lot_rules,
        },
        "metrics": {
            k: m.get(k)
            for k in (
                "cumulative_return", "annualized_return", "annualized_volatility", "sharpe",
                "sortino", "calmar", "max_drawdown", "final_nav", "total_costs", "total_fees",
                "total_commission", "total_stamp_duty", "total_transfer_fee", "total_slippage_cost",
                "total_cost_ratio_of_avg_nav", "total_cost_ratio_of_traded_notional",
                "total_traded_notional", "buy_count", "sell_count", "order_count",
                "rejected_order_count", "order_rejection_rate",
                "turnover_annualized", "turnover", "avg_position_count", "avg_cash_weight",
                "n_trades", "trade_count", "exposure", "dividends_received",
            )
        },
        "active_plus": active,
        "yearly_returns": yearly,
        "avg_cash_weight": avg_cash,
        "avg_positions": avg_pos,
        "fill_rate_proxy": fill_rate,
        "rejected_order_count": rej,
        "rejection_reasons": reasons,
        "info": info_keep,
        "delisting_settlement_pnl": delist_pnl,
        "benchmark_ew_metrics": (res.benchmark_metrics or {}).get("equal_weight"),
        "benchmark_index_metrics": (res.benchmark_metrics or {}).get("index"),
        **kw,
    }
    if extra:
        rec.update(extra)
    return clean(rec)


def monthly_returns(dates: list[dt.date], nav: np.ndarray, initial: float = 1_000_000.0) -> dict[str, float]:
    out: dict[str, float] = {}
    prev = initial
    by_month: dict[str, list[float]] = {}
    for d, v in zip(dates, nav, strict=True):
        by_month.setdefault(f"{d.year:04d}-{d.month:02d}", []).append(float(v))
    for ym in sorted(by_month):
        vals = by_month[ym]
        out[ym] = float(vals[-1] / prev - 1.0)
        prev = vals[-1]
    return out


def rolling_metrics(dates: list[dt.date], nav: np.ndarray, windows_months: tuple[int, ...] = (12, 36)) -> dict[str, Any]:
    """Full-window rolling cumulative return & Sharpe (no short-window scaling)."""
    if len(nav) < 3:
        return {}
    import bisect

    ords = [d.toordinal() for d in dates]
    out: dict[str, Any] = {}
    for wm in windows_months:
        days = int(round(wm * 30.4375))
        win_rets = []
        ann_rets = []
        sharpes = []
        for end_i in range(1, len(nav)):
            st = bisect.bisect_left(ords, ords[end_i] - days)
            if st >= end_i:
                continue
            if ords[end_i] - ords[st] < days - 10:
                continue
            sub = nav[st : end_i + 1]
            r = np.diff(sub) / sub[:-1]
            if len(r) < 200:
                continue
            ret = float(sub[-1] / sub[0] - 1.0)
            win_rets.append(ret)
            ann_rets.append(float((sub[-1] / sub[0]) ** (252.0 / len(r)) - 1.0) if sub[-1] > 0 else -1.0)
            sd = float(np.std(r, ddof=1) * math.sqrt(252.0))
            sharpes.append(float(np.mean(r) * 252.0 / sd) if sd > 0 else None)
        out[f"{wm}m"] = {
            "n_obs": len(win_rets),
            "window_days": days,
            "min_return": float(np.min(win_rets)) if win_rets else None,
            "median_return": float(np.median(win_rets)) if win_rets else None,
            "max_return": float(np.max(win_rets)) if win_rets else None,
            "positive_share": float(np.mean(np.array(win_rets) > 0)) if win_rets else None,
            "min_annualized_return": float(np.min(ann_rets)) if ann_rets else None,
            "median_annualized_return": float(np.median(ann_rets)) if ann_rets else None,
            "max_annualized_return": float(np.max(ann_rets)) if ann_rets else None,
            "median_sharpe": float(np.median([x for x in sharpes if x is not None])) if any(x is not None for x in sharpes) else None,
            "pct_time_positive": float(np.mean(np.array(win_rets) > 0)) if win_rets else None,
            "note": "full-window cumulative return requiring >=200 trading days and ~window calendar span; no short-window scaling",
        }
    return out


# ---------------------------------------------------------- exposure analysis
def selection_exposures(
    cache: WeeklyCache,
    factor_matrix: np.ndarray,
    mask_dates: np.ndarray,
    *,
    top_n: int = 30,
    ascending: bool = True,
    direction_name: str = "low",
) -> dict[str, Any]:
    elig = cache.eligibility()
    ind, labels = cache.industry()
    cap = cache.factor("log_market_cap")
    float_cap = cache.factor("log_float_market_cap")
    amt = cache.factor("amount_mean_20")
    vol = cache.factor("volatility_20")
    mom = cache.factor("momentum_20")
    rev = cache.factor("reversal_20")
    per_date = []
    ind_counts: dict[str, int] = {}
    ind_weight: dict[str, float] = {}
    total_sel = 0
    for i in range(cache.n_dates):
        if not mask_dates[i]:
            continue
        ok = elig[i] & np.isfinite(factor_matrix[i])
        if ok.sum() < top_n:
            continue
        cols = np.flatnonzero(ok)
        vals = factor_matrix[i, cols]
        order = np.argsort(vals, kind="mergesort")
        if not ascending:
            order = order[::-1]
        chosen = cols[order[:top_n]]
        row = {"date": str(cache.dates[i]), "n": len(chosen)}
        # percentiles vs universe
        for name, mat in (
            ("log_market_cap", cap), ("log_float_market_cap", float_cap),
            ("amount_mean_20", amt), ("volatility_20", vol),
            ("momentum_20", mom), ("reversal_20", rev),
        ):
            univ = mat[i][ok]
            univ = univ[np.isfinite(univ)]
            sel = mat[i][chosen]
            sel = sel[np.isfinite(sel)]
            if len(univ) > 5 and len(sel) > 0:
                med = float(np.median(sel))
                pct = float(np.mean(univ <= med))
                row[f"{name}_median_pct"] = pct
                row[f"{name}_median"] = med
        if ind.shape[2] > 0 and len(labels) == ind.shape[2]:
            codes = ind[i, chosen, :]
            tot = np.zeros(len(labels))
            for k in range(len(labels)):
                tot[k] = float(np.sum(codes[:, k]))
            if tot.sum() > 0:
                for k, lab in enumerate(labels):
                    if tot[k] > 0:
                        ind_counts[lab] = ind_counts.get(lab, 0) + int(tot[k])
                        ind_weight[lab] = ind_weight.get(lab, 0.0) + float(tot[k] / len(chosen))
                total_sel += len(chosen)
        per_date.append(row)
    agg = {}
    for key in ("log_market_cap_median_pct", "log_float_market_cap_median_pct", "amount_mean_20_median_pct", "volatility_20_median_pct", "momentum_20_median_pct", "reversal_20_median_pct"):
        vals = [r[key] for r in per_date if key in r]
        agg[key] = {"mean": float(np.mean(vals)) if vals else None, "p10": float(np.quantile(vals, 0.1)) if vals else None, "p90": float(np.quantile(vals, 0.9)) if vals else None}
    top_ind = sorted(ind_weight.items(), key=lambda kv: -kv[1])[:8]
    return {
        "direction": direction_name,
        "top_n": top_n,
        "n_rebalance_dates": len(per_date),
        "exposure_percentile_vs_universe": agg,
        "industry_weight_avg": {k: (v / max(len(per_date), 1)) for k, v in sorted(ind_weight.items(), key=lambda kv: -kv[1])},
        "top_industries": [{"industry": k, "avg_weight": v / max(len(per_date), 1)} for k, v in top_ind],
        "industry_note": "CSRC PIT snapshots start 2019; earlier periods mostly unknown category; weights include unknown." if labels else "industry data unavailable",
        "per_date_sample": per_date[:3] + per_date[-3:] if len(per_date) > 6 else per_date,
    }


def style_attribution(
    cache: WeeklyCache,
    factor_matrix: np.ndarray,
    fwd: np.ndarray,
    mask_dates: np.ndarray,
    *,
    top_n: int = 30,
    ascending: bool = True,
) -> dict[str, Any]:
    """Approximate weekly cross-sectional factor attribution for a top-N strategy."""
    elig = cache.eligibility()
    exps_names = ["log_market_cap", "amount_mean_20", "volatility_20", "momentum_20", "reversal_20", "log_float_market_cap"]
    mats = {n: cache.factor(n) for n in exps_names}
    ind, labels = cache.industry()
    contrib: dict[str, list[float]] = {n: [] for n in exps_names}
    contrib["market"] = []
    contrib["industry"] = []
    contrib["specific"] = []
    dates_out = []
    active_series = []
    port_series = []
    for i in range(cache.n_dates):
        if not mask_dates[i]:
            continue
        ok = elig[i] & np.isfinite(factor_matrix[i]) & np.isfinite(fwd[i])
        for n in exps_names:
            ok &= np.isfinite(mats[n][i])
        if ok.sum() < 100:
            continue
        cols = np.flatnonzero(ok)
        r = fwd[i][cols]
        # demeaned percentile exposures
        Xparts = []
        for n in exps_names:
            v = rank01(mats[n][i][cols])
            Xparts.append(v - np.mean(v))
        if ind.shape[2] > 0:
            for k in range(ind.shape[2]):
                v = ind[i][cols, k]
                Xparts.append(v - np.mean(v))
            n_ind_cols = ind.shape[2]
        else:
            n_ind_cols = 0
        X = np.column_stack(Xparts)
        # ridge-stabilised OLS
        XtX = X.T @ X + 1e-6 * np.eye(X.shape[1])
        beta = np.linalg.solve(XtX, X.T @ r)
        # portfolio exposures (demeaned vs universe)
        sel_vals = factor_matrix[i][cols]
        order = np.argsort(sel_vals, kind="mergesort")
        if not ascending:
            order = order[::-1]
        pick = order[:top_n]
        port_mean = float(np.mean(r[pick]))
        univ_mean = float(np.mean(r))
        act = port_mean - univ_mean
        # exposure difference between portfolio and universe means
        diff = []
        for n in exps_names:
            vv = rank01(mats[n][i][cols])
            diff.append(float(np.mean(vv[pick]) - np.mean(vv)))
        if n_ind_cols:
            ind_exp = np.zeros(n_ind_cols)
            for k in range(n_ind_cols):
                v = ind[i][cols, k]
                ind_exp[k] = float(np.mean(v[pick]) - np.mean(v))
            diff.extend(ind_exp.tolist())
        diff_arr = np.asarray(diff)
        fac_contrib = diff_arr * beta
        for j, n in enumerate(exps_names):
            contrib[n].append(float(fac_contrib[j]))
        if n_ind_cols:
            contrib["industry"].append(float(np.sum(fac_contrib[len(exps_names):])))
        else:
            contrib["industry"].append(0.0)
        # market: average universe return approximated as mean; active vs EW subtracts univ_mean
        predicted_active = float(np.sum(fac_contrib))
        contrib["market"].append(0.0)
        contrib["specific"].append(float(act - predicted_active))
        active_series.append(float(act))
        port_series.append(float(port_mean))
        dates_out.append(str(cache.dates[i]))
    totals = {k: float(np.sum(v)) for k, v in contrib.items()}
    float(np.mean(active_series)) * len(active_series) if active_series else None
    return {
        "method": "weekly cross-sectional ridge-stabilised regression on rank exposures (cap, amount, vol, momentum, reversal, float cap, industry) with demeaned portfolio exposure contributions; approximate, arithmetic sum of weekly active return contributions",
        "n_dates": len(dates_out),
        "total_weekly_active_return_sum": float(np.sum(active_series)) if active_series else None,
        "portfolio_mean_weekly_return_sum": float(np.sum(port_series)) if port_series else None,
        "contributions_sum": totals,
        "mean_weekly_active_return": float(np.mean(active_series)) if active_series else None,
        "specific_share_of_active_sum": (totals.get("specific", 0.0) / float(np.sum(active_series))) if active_series and abs(float(np.sum(active_series))) > 1e-12 else None,
        "note": "Specific residual is unexplained, not alpha; contributions are approximate and not a substitute for risk-model attribution.",
    }


def double_sort_analysis(
    cache: WeeklyCache,
    primary: str,
    secondary: str,
    mask_dates: np.ndarray,
    *,
    buckets: int = 5,
    fwd_h: int = 5,
) -> dict[str, Any]:
    fwd = cache.forward(fwd_h)
    elig = cache.eligibility()
    p = cache.factor(primary)
    s = cache.factor(secondary)
    grid_sum: list[list[list[float]]] = [[[] for _ in range(buckets)] for _ in range(buckets)]
    for i in range(cache.n_dates):
        if not mask_dates[i]:
            continue
        ok = elig[i] & np.isfinite(p[i]) & np.isfinite(s[i]) & np.isfinite(fwd[i])
        if ok.sum() < buckets * buckets * 5:
            continue
        cols = np.flatnonzero(ok)
        pv = p[i][cols]
        sv = s[i][cols]
        rv = fwd[i][cols]
        len(cols)
        # ascending buckets: bucket 0 = lowest
        bp = np.floor(rank01(pv) * buckets).astype(int).clip(0, buckets - 1)
        bs = np.floor(rank01(sv) * buckets).astype(int).clip(0, buckets - 1)
        for a in range(buckets):
            for b in range(buckets):
                m = (bp == a) & (bs == b)
                if m.sum() >= 3:
                    grid_sum[a][b].append(float(np.mean(rv[m])))
    means = [[float(np.mean(grid_sum[a][b])) if grid_sum[a][b] else None for b in range(buckets)] for a in range(buckets)]
    counts = [[len(grid_sum[a][b]) for b in range(buckets)] for a in range(buckets)]
    def cum_of(a: int, b: int) -> float | None:
        arr = grid_sum[a][b]
        return float(np.prod([1.0 + x for x in arr]) - 1.0) if arr else None
    return {
        "primary": primary,
        "secondary": secondary,
        "buckets": buckets,
        "direction": "ascending (0 = lowest)",
        "forward_horizon_weeks": fwd_h,
        "cell_mean_weekly_return": means,
        "cell_cumulative_theoretical_return": [[cum_of(a, b) for b in range(buckets)] for a in range(buckets)],
        "cell_n": counts,
        "cell_00_low_low_cum": cum_of(0, 0),
        "cell_0_last_low_primary_high_secondary_cum": cum_of(0, buckets - 1),
        "note": "Theoretical frictionless execution-aware forward returns; no costs/lots.",
    }


def compute_ic_table(cache: WeeklyCache, factor_names: list[str], mask_dates: np.ndarray, horizon: int = 5) -> dict[str, Any]:
    fwd = cache.forward(horizon)
    elig = cache.eligibility()
    out = {}
    for f in factor_names:
        try:
            mat = cache.factor(f)
        except KeyError:
            continue
        stats, dates, arr = rank_ic_series(mat, fwd, elig, mask_dates)
        # yearly RankIC
        by_year: dict[str, list[float]] = {}
        for i, v in zip(dates, arr, strict=True):
            by_year.setdefault(str(cache.dates[i].year), []).append(float(v))
        stats["yearly_rank_ic"] = {y: float(np.mean(v)) for y, v in sorted(by_year.items())}
        out[f] = stats
    return out


def factor_rank_correlations(cache: WeeklyCache, names: list[str], mask_dates: np.ndarray) -> dict[str, Any]:
    elig = cache.eligibility()
    mats = {n: cache.factor(n) for n in names}
    pair_sum: dict[str, list[float]] = {}
    for i in range(cache.n_dates):
        if not mask_dates[i]:
            continue
        ok = elig[i].copy()
        for n in names:
            ok &= np.isfinite(mats[n][i])
        if ok.sum() < 50:
            continue
        ranks = {n: rank01(mats[n][i][ok]) for n in names}
        for a_i in range(len(names)):
            for b_i in range(a_i + 1, len(names)):
                a, b = names[a_i], names[b_i]
                if np.std(ranks[a]) > 0 and np.std(ranks[b]) > 0:
                    pair_sum.setdefault(f"{a}__{b}", []).append(float(np.corrcoef(ranks[a], ranks[b])[0, 1]))
    return {
        "pair_mean_rank_correlation": {k: float(np.mean(v)) for k, v in sorted(pair_sum.items())},
        "pair_abs_mean_rank_correlation": {k: float(abs(np.mean(v))) for k, v in sorted(pair_sum.items())},
        "names": names,
    }


def record_attempt(
    store: DataStore,
    research_id: str,
    version: int,
    attempt_key: str,
    *,
    label: str | None = None,
    params: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    status: str = "completed",
) -> None:
    import sqlite3

    from quantlab.agent.store import connect, now_utc

    conn = connect(store)
    try:
        conn.execute(
            """INSERT OR REPLACE INTO experiment_attempts
            (research_id, version, attempt_key, label, params_json, result_json, status, created_at)
            VALUES (?,?,?,?,?,?,?,?)""",
            (
                research_id, int(version), attempt_key, label,
                json.dumps(clean(params or {}), ensure_ascii=False, sort_keys=True, default=str),
                json.dumps(clean(result or {}), ensure_ascii=False, sort_keys=True, default=str),
                status, now_utc(),
            ),
        )
        conn.commit()
    except sqlite3.Error:
        pass
    finally:
        conn.close()


def load_attempts(store: DataStore, research_id: str, version: int) -> list[dict[str, Any]]:
    from quantlab.agent.store import connect

    conn = connect(store)
    try:
        rows = conn.execute(
            "SELECT * FROM experiment_attempts WHERE research_id=? AND version=? ORDER BY id",
            (research_id, int(version)),
        ).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            for k in ("params_json", "result_json"):
                if d.get(k):
                    with contextlib.suppress(Exception):
                        d[k.replace("_json", "")] = json.loads(d[k])
            out.append(d)
        return out
    finally:
        conn.close()


def label_cutoff_mask(cache: WeeklyCache, mask: np.ndarray, *, cutoff: dt.date | None = None, horizon_days: int = 7) -> np.ndarray:
    """Exclude weekly signal dates whose forward label window extends past data cutoff.

    Weekly cache forward returns h=5 use next-open entry to close at t+5; a signal
    within ~7 calendar days of the cutoff uses post-cutoff bars.  Engine backtests
    still trade through the cutoff (marking only known bars); label-based analyses
    (IC, quantiles, theoretical top30) must exclude the affected last signal.
    """
    cut = cutoff or dt.date(2025, 12, 31)
    out = mask.copy()
    for i, d in enumerate(cache.dates):
        if out[i] and d + dt.timedelta(days=int(horizon_days)) > cut:
            out[i] = False
    return out
