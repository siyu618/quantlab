"""Point-in-time style & industry exposures for the lightweight risk model.

Exposures are computed from the dense PIT research panel (bars, PIT shares via
the factor engine, PIT industry snapshots).  Every exposure at date *t* uses
data up to close *t* only.  Style exposures are cross-sectionally standardized
(winsorized z-scores) per date; industry dummies use the PIT CSRC sector
(first letter of the CSRC code, e.g. ``J66`` -> ``J``).  Missing style values
are set to 0 (= cross-sectional mean) after standardization and their missing
rate is reported; unknown industry has all dummies 0 (reference group).

This is a **transparent academic-style factor model**, not a commercial Barra
model.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from typing import Any

import numpy as np
import polars as pl

from quantlab.risk.base import STYLE_FACTORS, RiskModelError, RiskModelSpec


@dataclass
class ExposurePanel:
    dates: list[dt.date]
    symbols: list[str]
    style_names: tuple[str, ...]
    style: np.ndarray  # [n_dates, n_syms, n_styles] float32, standardized
    industry_names: tuple[str, ...]
    industry: np.ndarray  # [n_dates, n_syms, n_ind] float32, 0/1
    industry_labels: dict[str, str] = field(default_factory=dict)
    missing_rates: dict[str, float] = field(default_factory=dict)
    meta: dict[str, Any] = field(default_factory=dict)
    _date_to_idx: dict[dt.date, int] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self._date_to_idx = {d: i for i, d in enumerate(self.dates)}
        if len(self.dates) != self.style.shape[0]:
            raise RiskModelError("exposure dates and style array length mismatch")

    @property
    def n_dates(self) -> int:
        return len(self.dates)

    @property
    def n_syms(self) -> int:
        return len(self.symbols)

    @property
    def factor_names(self) -> tuple[str, ...]:
        return tuple(self.style_names) + tuple(f"industry:{x}" for x in self.industry_names)

    def has_date(self, d: dt.date) -> bool:
        return d in self._date_to_idx

    def matrix(self, date: dt.date) -> np.ndarray:
        if date not in self._date_to_idx:
            raise RiskModelError(f"date {date} not in exposure panel")
        i = self._date_to_idx[date]
        return np.hstack([self.style[i], self.industry[i]]).astype(np.float64)

    def style_matrix(self, date: dt.date) -> np.ndarray:
        if date not in self._date_to_idx:
            raise RiskModelError(f"date {date} not in exposure panel")
        return self.style[self._date_to_idx[date]].astype(np.float64)

    def industry_matrix(self, date: dt.date) -> np.ndarray:
        if date not in self._date_to_idx:
            raise RiskModelError(f"date {date} not in exposure panel")
        return self.industry[self._date_to_idx[date]].astype(np.float64)

    def latest_date(self) -> dt.date:
        if not self.dates:
            raise RiskModelError("empty exposure panel")
        return max(self.dates)

    def frame(self, date: dt.date) -> pl.DataFrame:
        m = self.matrix(date)
        cols = {"symbol": self.symbols, "date": [date] * len(self.symbols)}
        for j, name in enumerate(self.factor_names):
            cols[name] = m[:, j]
        return pl.DataFrame(cols)


def _zscore_winsor(x: np.ndarray, cap: float = 3.0) -> tuple[np.ndarray, float]:
    """Cross-sectional z-score with winsorization; NaN -> 0 after transform."""
    out = np.zeros(len(x), dtype=np.float64)
    ok = np.isfinite(x)
    miss = 1.0 - float(ok.mean()) if len(x) else 1.0
    if ok.sum() < 2:
        return out, miss
    v = x[ok]
    med = float(np.median(v))
    # robust center using mean for z-score; winsorize raw first at 0.5/99.5 pct
    lo, hi = np.quantile(v, [0.005, 0.995])
    vw = np.clip(v, lo, hi)
    mu = float(vw.mean())
    sd = float(vw.std(ddof=0))
    if sd <= 1e-12:
        return out, miss
    z = np.clip((vw - mu) / sd, -cap, cap)
    out[ok] = z
    _ = med
    return out, miss


def _sector_of_code(code: int, labels: list[str]) -> str:
    if code <= 0 or code >= len(labels):
        return "unknown"
    label = str(labels[code] or "")
    return label[:1].upper() if label else "unknown"


def compute_exposures(
    panel: Any,
    dates: list[dt.date],
    *,
    spec: RiskModelSpec | None = None,
    probe: bool = False,
) -> ExposurePanel:
    """Compute PIT style + industry exposures at the requested dates.

    Parameters
    ----------
    panel:
        ``LLResearchPanel`` dense PIT research panel (already loaded, optionally
        with the Phase 3.5 float-share remediation overlay).
    dates:
        Sorted list of dates present in ``panel.calendar``.
    """
    spec = spec or RiskModelSpec()
    p = panel
    if not dates:
        raise RiskModelError("no dates supplied for exposure computation")
    dates = sorted(set(dates))
    date_to_row = p.date_to_row
    missing_rows = [str(d) for d in dates if d not in date_to_row]
    if missing_rows:
        raise RiskModelError(f"requested dates not in panel calendar: {missing_rows[:5]}")
    n_syms = p.n_syms
    n_dates = len(dates)
    # daily returns from adjusted close; NaN on gaps
    adj = p.adj_close.astype(np.float64)
    ret = np.full_like(adj, np.nan)
    if p.n_days > 1:
        prev = adj[:-1]
        cur = adj[1:]
        r = np.where(
            np.isfinite(prev) & np.isfinite(cur) & (prev > 0) & (cur > 0),
            cur / prev - 1.0,
            np.nan,
        )
        ret[1:] = r
    # market equal-weight daily return across finite stock returns
    ret_valid = np.isfinite(ret)
    mkt_ret = np.zeros(p.n_days, dtype=np.float64)
    for t in range(p.n_days):
        rv = ret[t][ret_valid[t]]
        mkt_ret[t] = float(rv.mean()) if len(rv) >= 10 else 0.0
    # log market cap / log float cap from factor engine (PIT, overlay-aware)
    log_mcap = p.factor_dense("log_market_cap", window_mode="trading_days", max_calendar_span=None)
    log_fcap = p.factor_dense("log_float_market_cap", window_mode="trading_days", max_calendar_span=None)
    # derive sector for each industry label index
    label_sector = ["unknown"] + [
        _sector_of_code(i + 1, p.industry_labels) for i in range(len(p.industry_labels) - 1)
    ]
    # Use the full set of CSRC broad sectors (stable independent of date) and
    # include an explicit "unknown" dummy when any requested date has missing
    # industry classification, so unknown-industry stocks are not pooled with
    # the omitted reference sector.  Reference sector is deterministic
    # (alphabetically last known sector) and omitted from the dummy columns.
    known_sectors = sorted({s for s in label_sector[1:] if s and s != "unknown"})
    date_rows_for_check = [int(date_to_row[d]) for d in dates]
    has_unknown = any(bool((p.industry_code[r] <= 0).any()) for r in date_rows_for_check)
    all_sectors = list(known_sectors)
    if has_unknown:
        all_sectors.append("unknown")
    if len(all_sectors) > max(1, int(spec.max_industries)):
        # deterministic cap: keep alphabetically first known sectors (+ unknown)
        limited = sorted(all_sectors)[: max(1, int(spec.max_industries))]
        if "unknown" in all_sectors and "unknown" not in limited:
            limited = limited[:-1] + ["unknown"]
        all_sectors = sorted(set(limited))
    if known_sectors:
        ref_sector: str | None = sorted(known_sectors)[-1]
    else:
        ref_sector = all_sectors[-1] if all_sectors else None
    ind_names = tuple(s for s in all_sectors if s != ref_sector)
    ind_index = {s: j for j, s in enumerate(ind_names)}
    sector_to_ind = np.full(len(p.industry_labels), -1, dtype=np.int64)
    for code_i in range(1, len(p.industry_labels)):
        sname = _sector_of_code(code_i, p.industry_labels)
        if sname in ind_index:
            sector_to_ind[code_i] = ind_index[sname]
    spec_style = STYLE_FACTORS
    style_arr = np.zeros((n_dates, n_syms, len(spec_style)), dtype=np.float32)
    ind_arr = np.zeros((n_dates, n_syms, len(ind_names)), dtype=np.float32)
    miss_acc: dict[str, list[float]] = {name: [] for name in spec_style}
    ind_unknown_frac: list[float] = []
    for di, d in enumerate(dates):
        r = int(date_to_row[d])
        d_ord = d.toordinal()
        # spec windows are in weekly observations -> convert to trading days (*5)
        w_beta = max(int(spec.beta_window) * 5, 20)
        b_start = max(0, r - w_beta + 1)
        rb = ret[b_start : r + 1]
        mb = mkt_ret[b_start : r + 1]
        # beta: cov(stock, market)/var(market) over common valid observations
        ok = np.isfinite(rb)
        m_b = mb[:, None]
        okm = ok & np.isfinite(m_b)
        x = np.where(okm, rb, 0.0)
        m = np.where(okm, m_b, 0.0)
        n_ok = okm.sum(axis=0).astype(np.float64)
        mean_x = x.sum(axis=0) / np.maximum(n_ok, 1.0)
        mean_m = m.sum(axis=0) / np.maximum(n_ok, 1.0)
        cov = ((x - mean_x) * (m - mean_m)).sum(axis=0) / np.maximum(n_ok - 1.0, 1.0)
        var_m = ((m - mean_m) ** 2).sum(axis=0) / np.maximum(n_ok - 1.0, 1.0)
        beta = np.where((n_ok >= 40) & (var_m > 1e-12), cov / np.maximum(var_m, 1e-12), np.nan)
        # vol / downside vol over the configured window (default 4 weeks = 20 days)
        vol_win = max(int(spec.vol_window) * 5, 5)
        v_start = max(0, r - vol_win + 1)
        rv = ret[v_start : r + 1]
        okv = np.isfinite(rv)
        nv = okv.sum(axis=0).astype(np.float64)
        mean_v = np.where(okv, rv, 0.0).sum(axis=0) / np.maximum(nv, 1.0)
        var_v = (((rv - mean_v) ** 2) * okv).sum(axis=0) / np.maximum(nv - 1.0, 1.0)
        vol20 = np.where(nv >= 10, np.sqrt(np.maximum(var_v, 0.0)), np.nan)
        neg = np.where(okv & (rv < 0), rv, 0.0)
        dvol = np.sqrt((neg**2).sum(axis=0) / np.maximum(nv, 1.0))
        dvol = np.where(nv >= 10, dvol, np.nan)
        # momentum / reversal
        ac = adj[r]

        def _lag(row: int, k: int) -> np.ndarray:
            if row - k < 0:
                return np.full(n_syms, np.nan)
            return adj[row - k]

        ac20 = _lag(r, 20)
        rev = np.where(
            np.isfinite(ac) & np.isfinite(ac20) & (ac20 > 0),
            -(ac / np.maximum(ac20, 1e-12) - 1.0),
            np.nan,
        )
        mom_k = int(spec.momentum_lookback) * 5
        skip_k = int(spec.momentum_skip) * 5
        m0 = _lag(r, skip_k)
        m1 = _lag(r, mom_k + skip_k)
        mom = np.where(
            np.isfinite(m0) & np.isfinite(m1) & (m1 > 0),
            m0 / np.maximum(m1, 1e-12) - 1.0,
            np.nan,
        )
        # liquidity: log mean amount over last 20 trading days (missing=0 amount)
        amt = p.amount[v_start : r + 1]
        amt_valid = np.isfinite(amt) & (amt > 0)
        n_a = amt_valid.sum(axis=0)
        mean_amt = np.where(amt_valid, amt, 0.0).sum(axis=0) / np.maximum(n_a, 1.0)
        liq = np.where(n_a >= 5, np.log(np.maximum(mean_amt, 1.0)), np.nan)
        # caps & price
        lm = log_mcap[r].astype(np.float64)
        lf = log_fcap[r].astype(np.float64)
        close = p.close[r].astype(np.float64)
        lp = np.where(np.isfinite(close) & (close > 0), np.log(np.maximum(close, 1e-12)), np.nan)
        alive = (p.list_date_ord <= d_ord) & (p.delist_date_ord > d_ord)
        age_days = np.where(alive, np.maximum(d_ord - p.list_date_ord, 0), 0)
        lage = np.where(alive, np.log1p(age_days / 365.0), np.nan)
        raw_styles = [beta, lm, lf, liq, vol20, dvol, mom, rev, lp, lage]
        for si, (name, arr) in enumerate(zip(spec_style, raw_styles, strict=True)):
            z, miss = _zscore_winsor(arr.astype(np.float64), cap=spec.winsor_z)
            style_arr[di, :, si] = z.astype(np.float32)
            miss_acc[name].append(miss)
        # industry dummies (unknown index when available; reference sector -> -1)
        codes = p.industry_code[r]
        known_code = (codes > 0) & (codes < len(sector_to_ind))
        mapped = np.where(known_code, sector_to_ind[np.clip(codes, 0, len(sector_to_ind) - 1)], -1)
        unknown_missing = (~known_code)
        unk_idx = ind_index.get("unknown")
        if unk_idx is not None:
            mapped = np.where(unknown_missing, unk_idx, mapped)
        unk = float(unknown_missing.mean()) if n_syms else 0.0
        ind_unknown_frac.append(unk)
        for j in range(len(ind_names)):
            ind_arr[di, :, j] = (mapped == j).astype(np.float32)
    miss_rates = {
        name: float(np.mean(v)) if v else 0.0 for name, v in miss_acc.items()
    }
    meta = {
        "spec": spec.to_dict(),
        "style_names": list(spec_style),
        "style_source": "PIT adjusted-close returns, PIT share-capital caps, PIT amount, listing dates",
        "industry_source": "PIT CSRC industry_csrc snapshots (sector = first letter of industry_code)",
        "industry_level": "sector",
        "industry_reference": ref_sector,
        "industry_missing_fraction_mean": float(np.mean(ind_unknown_frac)) if ind_unknown_frac else 0.0,
        "industry_gap_note": (
            "PIT CSRC industry snapshots are available as 49 quarterly files starting 2015-01-30 (genuinely "
            "historical, not backfilled). Unknown/missing industry (primarily names before their first snapshot) "
            "uses an explicit 'unknown' dummy when present; coverage and unknown fractions are reported."
        ),
        "missing_style_rates": miss_rates,
        "standardization": f"cross-sectional per date, winsorized z-score cap={spec.winsor_z}, missing->0",
    }
    return ExposurePanel(
        dates=dates,
        symbols=list(p.symbols),
        style_names=tuple(spec_style),
        style=style_arr,
        industry_names=ind_names,
        industry=ind_arr,
        industry_labels={s: s for s in ind_names},
        missing_rates=miss_rates,
        meta=meta,
    )
