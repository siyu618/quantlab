"""Phase 3.2 shadow portfolio — local simulated forward validation (Phase 3.2).

This module implements *local simulation only*: no broker connection, no real
orders, no external scheduled tasks.  Each prediction is produced from close
data available on ``signal_date`` and records the target equal-weight holdings
for the next trading day ``target_date`` together with:

* the eligible universe snapshot (hash + full symbol list parquet),
* the warehouse ``data_version``,
* the implementation fingerprint / git commit (engine, factor, strategy,
  execution, data hashes).

Predictions are **write-once**: an existing prediction file is never overwritten
(identical regeneration is an idempotent no-op; any differing payload raises
``ShadowImmutabilityError``).  Later actual market data can be used to validate
the saved predictions: gross and approximate-cost simulated NAV, equal-weight
benchmark comparison, tracking error, hit rate and turnover.  Predictions
generated for historical dates are explicitly labelled ``historical_replay``;
they are NOT genuine out-of-sample evidence.  ``prospective_snapshot`` is used
only for dates whose signal is generated from the latest available close.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.errors import QuantlabError
from quantlab.experiments.fingerprint import compute_implementation_fingerprint
from quantlab.timeutil import now_iso, parse_date

SCHEMA = "quantlab.shadow_prediction.v1"
DEFAULT_TOP_N = 30
DEFAULT_FACTOR = "amount_mean_20"
DEFAULT_MIN_LISTING_DAYS = 250
DEFAULT_ST_SOURCE = "legacy"
# Approximate one-way proportional cost used only for the shadow net-NAV
# sensitivity: commission 3bp + transfer 0.1bp + slippage 5bp + half of the 5bp
# sell stamp duty (half of one-way traded notional is a sell on average).
SHADOW_ONE_WAY_COST = 0.0003 + 0.00001 + 0.0005 + 0.00025


class ShadowImmutabilityError(QuantlabError):
    """Raised when a write would overwrite an existing shadow prediction."""


def shadow_dir(store: Any) -> Path:
    out = Path(store.settings.artifacts_dir) / "research" / "phase3_2" / "shadow"
    out.mkdir(parents=True, exist_ok=True)
    return out


def _canonical(payload: dict[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


# Prediction content is immutable.  Provenance metadata (implementation
# fingerprint / git commit and the volatile generation timestamp or snapshot
# marker) may legitimately differ when the same PIT signal is regenerated under
# a newer code version; in that case the historical file is left untouched and
# reported as "identical_content" (never overwritten).
_PREDICTION_CONTENT_KEYS: tuple[str, ...] = (
    "schema",
    "signal_date",
    "target_date",
    "strategy",
    "factor",
    "params",
    "symbols",
    "factor_values",
    "n_eligible",
    "eligible_universe_sha256",
    "data_version",
    "mode",
)
_VOLATILE_KEYS: frozenset[str] = frozenset(
    {"generated_at", "universe_snapshot_status", "universe_snapshot_file"}
)


def _write_once(path: Path, payload: dict[str, Any], *, allow_identical: bool = True) -> str:
    """Write JSON write-once. Returns 'created' | 'identical' | 'identical_content'."""
    text = json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, default=str)
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            old = json.loads(path.read_text(encoding="utf-8"))
        except Exception as exc:  # noqa: BLE001
            raise ShadowImmutabilityError(f"existing shadow file is unreadable: {path}") from exc
        old_content = {k: old.get(k) for k in _PREDICTION_CONTENT_KEYS}
        new_content = {k: payload.get(k) for k in _PREDICTION_CONTENT_KEYS}
        if _canonical(old_content) != _canonical(new_content):
            raise ShadowImmutabilityError(
                f"refusing to overwrite existing shadow prediction {path.name}: content differs "
                f"(old signal_date={old.get('signal_date')}, data_version={old.get('data_version')})"
            )
        a = {k: v for k, v in old.items() if k not in _VOLATILE_KEYS}
        b = {k: v for k, v in payload.items() if k not in _VOLATILE_KEYS}
        if _canonical(a) != _canonical(b):
            # Same prediction content, different provenance (e.g. newer code
            # fingerprint).  Keep the historical record as-is.
            if allow_identical:
                return "identical_content"
            raise ShadowImmutabilityError(
                f"shadow prediction already exists with different provenance: {path.name}"
            )
        if allow_identical:
            return "identical"
        raise ShadowImmutabilityError(f"shadow prediction already exists: {path.name}")
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)
    return "created"


def _impl_meta() -> dict[str, Any]:
    fp = compute_implementation_fingerprint()
    return {
        "implementation_fingerprint": fp.fingerprint,
        "engine_hash": fp.engine_hash,
        "strategy_hash": fp.strategy_hash,
        "factor_hash": fp.factor_hash,
        "execution_hash": fp.execution_hash,
        "data_hash": fp.data_hash,
        "dependency_hash": fp.dependency_hash,
        "git_commit": fp.git_commit,
        "git_dirty_fingerprint": fp.git_dirty_fingerprint,
    }


def _prediction_path(store: Any, signal_date: dt.date) -> Path:
    return shadow_dir(store) / "predictions" / f"{signal_date.isoformat()}.json"


def _snapshot_path(store: Any, signal_date: dt.date) -> Path:
    return shadow_dir(store) / "universe_snapshots" / f"{signal_date.isoformat()}.parquet"


def _select_top_n_low(values: np.ndarray, cols: np.ndarray, top_n: int) -> np.ndarray:
    """Deterministic lowest-``top_n`` selection with column-id tie-break."""
    if cols.size == 0 or top_n <= 0:
        return np.array([], dtype=np.int64)
    order = np.lexsort((cols, values))
    return cols[order[: min(top_n, cols.size)]]


def generate_predictions(
    store: Any,
    *,
    start_date: dt.date | str | None = None,
    end_date: dt.date | str | None = None,
    dates: list[dt.date] | None = None,
    latest: bool = False,
    top_n: int = DEFAULT_TOP_N,
    min_listing_days: int = DEFAULT_MIN_LISTING_DAYS,
    st_source: str = DEFAULT_ST_SOURCE,
    mode: str = "historical_replay",
    progress: Any = None,
) -> dict[str, Any]:
    """Generate immutable shadow predictions for signal dates.

    * ``dates`` — explicit signal dates (e.g. ``latest=True`` uses the last
      trading day with a bar in the warehouse);
    * ``start_date``/``end_date`` — every trading day in the range;
    * ``latest=True`` — the most recent trading day with stock bars.

    Signals use only data ≤ signal_date (point-in-time universe, trailing
    amount_mean_20, min listing days, legacy ST exclusion).  Target holdings
    are for the next trading day's open.
    """
    from quantlab.experiments.low_liquidity_research import load_research_panel

    if not (dates or latest or (start_date and end_date)):
        raise QuantlabError("generate_predictions requires dates, latest=True, or start_date+end_date")
    if mode not in ("historical_replay", "prospective_snapshot"):
        raise QuantlabError("mode must be historical_replay or prospective_snapshot")

    if latest:
        bars = store.read_dataset("stock_bars")
        last_date = bars["date"].max() if bars.height else None
        if last_date is None:
            raise QuantlabError("warehouse has no stock bars")
        dates = [last_date]
        start_date = last_date
        end_date = last_date
        if mode == "historical_replay":
            mode = "prospective_snapshot"
    elif dates is not None:
        start_date = min(dates)
        end_date = max(dates)
    else:
        start_date = parse_date(str(start_date))
        end_date = parse_date(str(end_date))

    # label buffer lets the calendar expose the next trading day (target date)
    panel = load_research_panel(
        store,
        start_date=start_date,
        end_date=end_date,
        warmup_calendar_days=400,
        label_buffer_days=12,
        progress=progress,
    )
    factor_panel = panel.factor_dense(
        DEFAULT_FACTOR, window_mode="trading_days", max_calendar_span=None
    )
    elig = panel.eligibility(
        st_source=st_source,
        min_listing_days=min_listing_days,
        exclude_st=True,
        require_tradable=True,
    )
    data_version = store.compute_data_version(record=False)
    impl = _impl_meta()
    if dates is None:
        signal_dates = [d for d in panel.window_dates if start_date <= d <= end_date]
    else:
        signal_dates = list(dates)
    signal_dates = sorted(set(signal_dates))

    created = identical = identical_content = 0
    skipped: list[str] = []
    n_files = len(signal_dates)
    for idx, sd in enumerate(signal_dates):
        row = panel.date_row(sd)
        if row is None:
            skipped.append(f"{sd}: not a trading day")
            continue
        if row + 1 >= panel.n_days:
            skipped.append(f"{sd}: no next trading day in calendar")
            continue
        target_date = panel.calendar[row + 1]
        vals = factor_panel[row].astype(np.float64)
        ok = elig[row] & np.isfinite(vals)
        cols = np.flatnonzero(ok)
        if cols.size == 0:
            skipped.append(f"{sd}: empty eligible universe")
            continue
        pick = _select_top_n_low(vals[cols], cols, int(top_n))
        symbols = [panel.symbols[int(c)] for c in pick]
        factor_values = [float(vals[int(c)]) for c in pick]
        eligible_symbols = [panel.symbols[int(c)] for c in cols]
        elig_hash = hashlib.sha256(
            "\n".join(eligible_symbols).encode("utf-8")
        ).hexdigest()
        # universe snapshot (write-once, immutable per signal date)
        snap_path = _snapshot_path(store, sd)
        snap_frame = pl.DataFrame(
            {
                "signal_date": [sd] * len(eligible_symbols),
                "symbol": eligible_symbols,
                "factor_value": [float(vals[int(c)]) for c in cols],
                "selected": [s in set(symbols) for s in eligible_symbols],
            }
        )
        snap_status = _write_snapshot(snap_path, snap_frame)
        payload = {
            "schema": SCHEMA,
            "signal_date": sd.isoformat(),
            "target_date": target_date.isoformat(),
            "strategy": "low_liquidity",
            "factor": DEFAULT_FACTOR,
            "params": {
                "top_n": int(top_n),
                "min_listing_days": int(min_listing_days),
                "st_source": st_source,
                "window_mode": "trading_days",
                "universe": "SH+SZ (research mode; known ST excluded)",
                "ranking": "lowest trailing 20-observation mean amount (ascending)",
            },
            "symbols": symbols,
            "factor_values": factor_values,
            "n_eligible": int(cols.size),
            "eligible_universe_sha256": elig_hash,
            "universe_snapshot_file": str(snap_path.relative_to(shadow_dir(store))),
            "universe_snapshot_status": snap_status,
            "data_version": data_version,
            "mode": mode,
            "generated_at": now_iso(),
            **impl,
        }
        status = _write_once(_prediction_path(store, sd), payload)
        if status == "created":
            created += 1
        elif status == "identical":
            identical += 1
        else:
            identical_content += 1
        if progress is not None and (idx % 200 == 0 or idx == n_files - 1):
            progress(
                f"shadow predictions: {idx + 1}/{n_files} (created={created}, "
                f"identical={identical}, identical_content={identical_content})"
            )
    summary = {
        "status": "completed",
        "schema": SCHEMA,
        "mode": mode,
        "signal_dates_requested": n_files,
        "created": created,
        "already_identical": identical,
        "already_identical_content": identical_content,
        "skipped": skipped[:50],
        "n_skipped": len(skipped),
        "data_version": data_version,
        "first_signal_date": signal_dates[0].isoformat() if signal_dates else None,
        "last_signal_date": signal_dates[-1].isoformat() if signal_dates else None,
        "shadow_dir": str(shadow_dir(store)),
        **impl,
    }
    _write_json_atomic(shadow_dir(store) / "last_generate.json", summary)
    return summary


def _write_snapshot(path: Path, frame: pl.DataFrame) -> str:
    if path.exists():
        # snapshot is deterministic for the same PIT data; verify same row count/hash
        old = pl.read_parquet(path)
        if old.height == frame.height and old["symbol"].to_list() == frame["symbol"].to_list():
            return "identical"
        raise ShadowImmutabilityError(f"refusing to overwrite existing universe snapshot {path.name}")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".parquet.tmp")
    frame.write_parquet(tmp)
    tmp.replace(path)
    return "created"


def _write_json_atomic(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, default=str),
        encoding="utf-8",
    )
    tmp.replace(path)


def list_predictions(store: Any) -> list[dict[str, Any]]:
    pdir = shadow_dir(store) / "predictions"
    if not pdir.exists():
        return []
    out = []
    for p in sorted(pdir.glob("*.json")):
        try:
            out.append(json.loads(p.read_text(encoding="utf-8")))
        except Exception:  # noqa: BLE001
            continue
    return out


def shadow_status(store: Any) -> dict[str, Any]:
    preds = list_predictions(store)
    validated = 0
    val_path = shadow_dir(store) / "validation.json"
    if val_path.exists():
        try:
            validated = int(json.loads(val_path.read_text(encoding="utf-8")).get("n_validated") or 0)
        except Exception:  # noqa: BLE001
            validated = 0
    modes: dict[str, int] = {}
    for p in preds:
        modes[str(p.get("mode"))] = modes.get(str(p.get("mode")), 0) + 1
    return {
        "n_predictions": len(preds),
        "modes": modes,
        "first_signal_date": preds[0]["signal_date"] if preds else None,
        "last_signal_date": preds[-1]["signal_date"] if preds else None,
        "last_target_date": preds[-1].get("target_date") if preds else None,
        "data_versions": sorted({str(p.get("data_version")) for p in preds}),
        "n_validated": validated,
        "validation_path": str(val_path) if val_path.exists() else None,
        "shadow_dir": str(shadow_dir(store)),
    }


def validate_predictions(
    store: Any,
    *,
    start_date: dt.date | str | None = None,
    end_date: dt.date | str | None = None,
    progress: Any = None,
) -> dict[str, Any]:
    """Validate saved predictions against subsequent actual market bars.

    For each prediction with ``signal_date`` t and ``target_date`` t+1:
    enter at the t+1 adjusted open (tradable required) and exit at the next
    trading day's adjusted open (fallback: last valid adjusted close in
    between, i.e. mark at last close on suspension).  Returns equal-weight
    across the saved target holdings.  Predictions whose target date has no
    actual bar yet are reported as pending (never fabricated).
    """
    from quantlab.experiments.low_liquidity_research import load_research_panel

    preds = list_predictions(store)
    if not preds:
        return {"status": "no_predictions", "n_validated": 0}
    if start_date is not None:
        sd0 = parse_date(str(start_date))
        preds = [p for p in preds if parse_date(p["signal_date"]) >= sd0]
    if end_date is not None:
        ed = parse_date(str(end_date))
        preds = [p for p in preds if parse_date(p["signal_date"]) <= ed]
    if not preds:
        return {"status": "no_predictions_in_range", "n_validated": 0}
    first_d = parse_date(preds[0]["target_date"])
    last_d = parse_date(preds[-1]["target_date"])
    # include enough calendar buffer to find the next trading day after last target
    panel = load_research_panel(
        store,
        start_date=first_d,
        end_date=last_d,
        warmup_calendar_days=400,
        label_buffer_days=12,
        progress=progress,
    )
    valid = panel.valid
    sym_col = {s: i for i, s in enumerate(panel.symbols)}
    # Track universe from snapshot for the EW benchmark
    dates_out: list[str] = []
    r_shadow_gross: list[float] = []
    r_shadow_net: list[float] = []
    r_ew: list[float] = []
    turnover_list: list[float] = []
    n_targets_list: list[int] = []
    n_priced_list: list[int] = []
    pending: list[dict[str, Any]] = []
    missing_entry_days = 0
    prev_symbols: set[str] | None = None
    for p in preds:
        tgt = parse_date(p["target_date"])
        r0 = panel.date_row(tgt)
        if r0 is None or r0 + 1 >= panel.n_days:
            pending.append({"signal_date": p["signal_date"], "target_date": p["target_date"], "reason": "target_date_not_in_calendar"})
            continue
        if r0 >= panel.n_days:
            pending.append({"signal_date": p["signal_date"], "target_date": p["target_date"], "reason": "no_next_trading_day"})
            continue
        r1 = r0 + 1
        # require actual bar on the target date in the window (not future-padded)
        if not valid[r0].any() or not valid[r1].any():
            pending.append(
                {
                    "signal_date": p["signal_date"],
                    "target_date": p["target_date"],
                    "reason": "actual_bars_not_yet_available",
                }
            )
            continue
        syms = [s for s in p["symbols"] if s in sym_col]
        if not syms:
            continue
        cols = np.array([sym_col[s] for s in syms], dtype=np.int64)
        rets_ = _period_stock_returns(panel, r0, r1, cols)
        ok = np.isfinite(rets_)
        if not ok.any():
            missing_entry_days += 1
            continue
        r_s = float(np.mean(rets_[ok]))
        # EW universe benchmark from saved snapshot (or panel eligibility fallback)
        snap_rel = p.get("universe_snapshot_file")
        uni_ret = None
        if snap_rel:
            sp = shadow_dir(store) / snap_rel
            if sp.exists():
                uni = pl.read_parquet(sp)["symbol"].to_list()
                ucols = np.array([sym_col[s] for s in uni if s in sym_col], dtype=np.int64)
                if ucols.size:
                    ur = _period_stock_returns(panel, r0, r1, ucols)
                    uok = np.isfinite(ur)
                    if uok.any():
                        uni_ret = float(np.mean(ur[uok]))
        if uni_ret is None:
            ur = _period_stock_returns(panel, r0, r1, np.arange(panel.n_syms, dtype=np.int64))
            uok = np.isfinite(ur)
            uni_ret = float(np.mean(ur[uok])) if uok.any() else float("nan")
        cur_set = set(p["symbols"])
        if prev_symbols is not None:
            union = cur_set | prev_symbols
            turn = 1.0 - len(cur_set & prev_symbols) / max(len(union), 1)
        else:
            turn = 1.0  # initial build
        prev_symbols = cur_set
        dates_out.append(str(tgt))
        r_shadow_gross.append(r_s)
        r_shadow_net.append((1.0 + r_s) * (1.0 - turn * SHADOW_ONE_WAY_COST) - 1.0)
        r_ew.append(uni_ret)
        turnover_list.append(turn)
        n_targets_list.append(len(p["symbols"]))
        n_priced_list.append(int(ok.sum()))
        if progress is not None and len(dates_out) % 500 == 0:
            progress(f"shadow validation: {len(dates_out)} days validated")

    if not dates_out:
        out = {
            "status": "no_validated_days",
            "n_predictions": len(preds),
            "n_validated": 0,
            "n_pending": len(pending),
            "pending_examples": pending[:10],
            "data_version": store.compute_data_version(record=False),
        }
        _write_json_atomic(shadow_dir(store) / "validation.json", out)
        return out
    rg = np.asarray(r_shadow_gross, dtype=np.float64)
    rn = np.asarray(r_shadow_net, dtype=np.float64)
    re = np.asarray(r_ew, dtype=np.float64)
    nav_g = np.cumprod(1.0 + rg)
    nav_n = np.cumprod(1.0 + rn)
    nav_ew = np.cumprod(1.0 + re)
    active = rg - re
    ok_act = np.isfinite(active)
    te = float(np.std(active[ok_act], ddof=1) * np.sqrt(252.0)) if ok_act.sum() > 1 else None
    corr = float(np.corrcoef(rg, re)[0, 1]) if len(rg) > 2 and np.std(rg) > 0 and np.std(re) > 0 else None
    def _perf(nav: np.ndarray, r: np.ndarray) -> dict[str, Any]:
        cum = float(nav[-1] - 1.0)
        years = max(len(r) / 252.0, 1e-9)
        ann = float((nav[-1]) ** (1.0 / years) - 1.0) if nav[-1] > 0 else -1.0
        vol = float(np.std(r, ddof=1) * np.sqrt(252.0)) if len(r) > 1 else None
        sharpe = float(ann / vol) if vol and vol > 0 else None
        peak = np.maximum.accumulate(nav)
        mdd = float(np.min(nav / peak - 1.0))
        return {"cumulative_return": cum, "annualized_return": ann, "annualized_volatility": vol, "sharpe": sharpe, "max_drawdown": mdd}
    perf_g = _perf(nav_g, rg)
    perf_n = _perf(nav_n, rn)
    perf_ew = _perf(nav_ew, re)
    hit = float(np.mean(rg[ok_act] > re[ok_act])) if ok_act.any() else None
    t_excess = (
        float(np.mean(active[ok_act]) / (np.std(active[ok_act], ddof=1) / np.sqrt(ok_act.sum())))
        if ok_act.sum() > 2 and np.std(active[ok_act], ddof=1) > 0
        else None
    )
    # compare against the Phase 3.1 / exp0 weekly engine reference when present
    phase_ref = None
    ref_path = Path(store.settings.artifacts_dir) / "experiments" / "phase3_2" / "exp0_reproduction.json"
    if ref_path.exists():
        try:
            ref = json.loads(ref_path.read_text(encoding="utf-8"))
            phase_ref = {
                "reference": "exp0 weekly low-liquidity engine run (different rebalance schedule/costs)",
                "engine_metrics": ref.get("metrics"),
                "shadow_daily_gross_annualized": perf_g["annualized_return"],
                "shadow_daily_net_annualized": perf_n["annualized_return"],
            }
        except Exception:  # noqa: BLE001
            phase_ref = None
    out = {
        "status": "completed",
        "n_predictions_considered": len(preds),
        "n_validated": len(dates_out),
        "n_pending": len(pending),
        "pending_examples": pending[:10],
        "missing_entry_days": missing_entry_days,
        "first_validated_date": dates_out[0],
        "last_validated_date": dates_out[-1],
        "gross_daily_equal_weight": perf_g,
        "net_daily_approx_cost": perf_n,
        "cost_assumption_one_way": SHADOW_ONE_WAY_COST,
        "equal_weight_universe_benchmark": perf_ew,
        "excess_return_gross": {k: (perf_g[k] - perf_ew[k]) for k in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown")},
        "tracking_error_annualized": te,
        "daily_return_correlation": corr,
        "hit_rate_vs_equal_weight": hit,
        "mean_daily_excess": float(np.mean(active[ok_act])) if ok_act.any() else None,
        "daily_excess_t_stat": t_excess,
        "avg_daily_turnover_one_way": float(np.mean(turnover_list)) if turnover_list else None,
        "avg_targets": float(np.mean(n_targets_list)) if n_targets_list else None,
        "avg_priced_targets": float(np.mean(n_priced_list)) if n_priced_list else None,
        "mode_mix": {m: sum(1 for p in preds if p.get("mode") == m) for m in sorted({str(p.get("mode")) for p in preds})},
        "engine_reference": phase_ref,
        "notes": [
            "Shadow validation is a local simulation using saved PIT predictions; no broker/real orders.",
            "Returns are gross adjusted-open to next adjusted-open (fallback: last valid adjusted close).",
            "Net sensitivity subtracts approximate one-way cost x daily turnover (not an engine cost simulation).",
            "Historical replay predictions are NOT independent out-of-sample evidence.",
        ],
        "data_version": store.compute_data_version(record=False),
    }
    _write_json_atomic(shadow_dir(store) / "validation.json", out)
    pl.DataFrame(
        {
            "date": dates_out,
            "shadow_gross_return": rg,
            "shadow_net_return": rn,
            "equal_weight_return": re,
            "turnover_one_way": turnover_list,
            "n_targets": n_targets_list,
            "n_priced": n_priced_list,
            "shadow_gross_nav": nav_g,
            "shadow_net_nav": nav_n,
            "equal_weight_nav": nav_ew,
        }
    ).write_parquet(shadow_dir(store) / "validation_nav.parquet")
    return out


def _period_stock_returns(panel: Any, r0: int, r1: int, cols: np.ndarray) -> np.ndarray:
    """Adjusted open (r0) -> adjusted open (r1) return; fallback last valid close."""
    adj_o = panel.adj_open
    adj_c = panel.adj_close
    valid = panel.valid
    tradable = panel.tradable
    out = np.full(len(cols), np.nan, dtype=np.float64)
    if len(cols) == 0:
        return out
    entry_ok = tradable[r0, cols] & np.isfinite(adj_o[r0, cols]) & (adj_o[r0, cols] > 0)
    if not entry_ok.any():
        return out
    entry = adj_o[r0, cols]
    exit_v = tradable[r1, cols] & np.isfinite(adj_o[r1, cols]) & (adj_o[r1, cols] > 0)
    exit_p = np.where(exit_v, adj_o[r1, cols], np.nan)
    missing = np.flatnonzero(entry_ok & ~exit_v)
    for j in missing:
        col = int(cols[j])
        seg_v = valid[r0:r1 + 1, col] & np.isfinite(adj_c[r0:r1 + 1, col]) & (adj_c[r0:r1 + 1, col] > 0)
        idx = np.flatnonzero(seg_v)
        if idx.size:
            exit_p[j] = adj_c[r0 + idx[-1], col]
    ok = entry_ok & np.isfinite(exit_p) & (exit_p > 0)
    out[ok] = exit_p[ok] / entry[ok] - 1.0
    return out
