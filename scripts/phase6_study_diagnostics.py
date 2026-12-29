#!/usr/bin/env python
"""Generic post-hoc diagnostics for Phase 6 Spec V2 studies (artifacts-based).

Not a research execution shortcut: all backtests are produced by the generic
Spec V2 executor.  This script only reads lineage artifacts (daily, trades,
positions, rejected orders, experiment records) to compute generic diagnostics:
tail rejection rates, delisting/suspension/limit rates, skew, max single-stock
loss, loss concentration, yearly/per-stock/top-N contribution, best/worst day
contribution, remove-extreme sensitivities (EX-POST ONLY), bear-market and
drawdown recovery, overnight vs intraday return decomposition.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.config import Settings
from quantlab.engine.lineage import LineageStore
from quantlab.storage.store import DataStore


def _num(x: Any) -> float | None:
    try:
        v = float(x)
        return v if math.isfinite(v) else None
    except (TypeError, ValueError):
        return None


def _frame(lin: LineageStore, aid: str | None) -> pl.DataFrame | None:
    if not aid:
        return None
    try:
        c = lin.get_content(aid)
        return c if isinstance(c, pl.DataFrame) else None
    except Exception:  # noqa: BLE001
        return None


def _max_drawdown_recovery(nav: np.ndarray, dates: list[dt.date]) -> dict[str, Any]:
    if len(nav) < 2:
        return {}
    peak = np.maximum.accumulate(nav)
    dd = nav / peak - 1.0
    mdd = float(dd.min())
    if mdd >= 0:
        return {"max_drawdown": 0.0, "recovery_days": 0, "recovered": True}
    trough = int(np.argmin(dd))
    peak_idx = int(np.argmax(nav[: trough + 1]))
    # recovery: first index after trough exceeding previous peak
    recovery = None
    for i in range(trough + 1, len(nav)):
        if nav[i] >= nav[peak_idx]:
            recovery = i
            break
    rec_days = (dates[recovery] - dates[trough]).days if recovery is not None else None
    return {
        "max_drawdown": mdd, "peak_date": dates[peak_idx].isoformat(), "trough_date": dates[trough].isoformat(),
        "recovery_date": dates[recovery].isoformat() if recovery is not None else None,
        "recovery_days": rec_days, "recovered": recovery is not None,
        "calendar_days_from_peak_to_trough": (dates[trough] - dates[peak_idx]).days,
    }


def _period_return(nav: np.ndarray, idx0: int, idx1: int) -> float | None:
    if idx0 < 0 or idx1 < 0 or idx1 >= len(nav) or nav[idx0] <= 0:
        return None
    return float(nav[idx1] / nav[idx0] - 1.0)


def diagnose_experiment(store: Any, lin: LineageStore, rec: dict[str, Any]) -> dict[str, Any]:
    refs = rec.get("artifact_refs_lineage") or {}
    daily = _frame(lin, refs.get("daily"))
    trades = _frame(lin, refs.get("trades"))
    positions = _frame(lin, refs.get("positions"))
    rejected = _frame(lin, refs.get("rejected_orders"))
    out: dict[str, Any] = {
        "experiment_name": rec.get("experiment_name"), "period": rec.get("period_name"),
        "status": rec.get("status"), "metrics": rec.get("metrics"),
        "fill_rate_proxy": rec.get("fill_rate_proxy"), "rejected_order_count": rec.get("rejected_order_count"),
        "rejection_reasons": rec.get("rejection_reasons"),
        "delisting_settlement_pnl": rec.get("delisting_settlement_pnl"),
        "capacity": rec.get("capacity"),
    }
    if daily is None or daily.height == 0:
        out["note"] = "no daily artifact"
        return out
    nav = daily["nav"].to_numpy().astype(np.float64)
    dates = [d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d)[:10]) for d in daily["date"].to_list()]
    rets = np.diff(nav) / nav[:-1] if len(nav) > 1 else np.array([])
    out["n_days"] = len(nav)
    out["cumulative_return"] = float(nav[-1] / nav[0] - 1.0) if nav[0] > 0 else None
    out["daily_return_skew"] = float(pl.Series(rets).skew()) if len(rets) > 5 and np.std(rets) > 0 else None
    out["daily_return_kurtosis"] = float(pl.Series(rets).kurtosis()) if len(rets) > 5 and np.std(rets) > 0 else None
    out["mdd_recovery"] = _max_drawdown_recovery(nav, dates)
    # yearly contribution
    yearly = {}
    year_ret = []
    start_val = nav[0]
    for y in sorted({d.year for d in dates}):
        idx = [i for i, d in enumerate(dates) if d.year == y]
        if not idx:
            continue
        prev_val = nav[idx[0] - 1] if idx[0] > 0 else start_val
        r = float(nav[idx[-1]] / prev_val - 1.0) if prev_val > 0 else None
        yearly[str(y)] = r
        year_ret.append((str(y), r))
    out["yearly_returns"] = yearly
    if year_ret:
        contrib = [(y, (nav[[i for i, d in enumerate(dates) if d.year == int(y)][-1]] - (nav[[i for i, d in enumerate(dates) if d.year == int(y)][0] - 1] if [i for i, d in enumerate(dates) if d.year == int(y)][0] > 0 else 0))) for y, _ in year_ret]
        abs_sum = sum(abs(v) for _, v in contrib) or 1.0
        top = max(contrib, key=lambda kv: abs(kv[1]))
        out["yearly_pnl_contribution"] = {y: float(v) for y, v in contrib}
        out["top_year_contribution_share"] = abs(top[1]) / abs_sum
        out["top_year"] = top[0]
    # extreme day diagnostics (EX-POST ONLY)
    if len(rets) >= 15:
        order = np.argsort(rets)
        wk = min(10, len(rets) // 4)
        worst_idx = set(order[:wk].tolist())
        best_idx = set(order[-wk:].tolist())
        best_days = {f"{dates[i + 1].isoformat()}": float(rets[i]) for i in sorted(best_idx)}
        worst_days = {f"{dates[i + 1].isoformat()}": float(rets[i]) for i in sorted(worst_idx)}
        # cumulative return removing best/worst days (approximate multiplicative)
        def comp_excl(excl: set[int]) -> float:
            keep = [rets[i] for i in range(len(rets)) if i not in excl]
            return float(np.prod([1 + x for x in keep]) - 1.0) if keep else 0.0
        out["best_worst_days_ex_post"] = {
            "k": wk,
            "top_k_best_days": best_days,
            "top_k_worst_days": worst_days,
            "cumulative_all": out["cumulative_return"],
            "cumulative_ex_best_k_days": comp_excl(best_idx),
            "cumulative_ex_worst_k_days": comp_excl(worst_idx),
            "note": "EX-POST diagnostic only; not a tradable strategy",
        }
    # bear market: EW benchmark drawdown > 10% episodes
    if "benchmark_ew_nav" in daily.columns:
        ew = daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
        ok = np.isfinite(ew) & (ew > 0)
        if ok.sum() > 10:
            ew_f = np.where(ok, ew, np.nan)
            peak = np.fmax.accumulate(np.nan_to_num(ew_f, nan=0.0))
            ew_dd = np.where(ok, ew_f / peak - 1.0, np.nan)
            bear = ew_dd <= -0.10
            if bear.any():
                strategy_bear = []
                i = 0
                n = len(ew_dd)
                while i < n:
                    if bear[i] and not np.isnan(ew_dd[i]):
                        j = i
                        while j + 1 < n and bear[j + 1]:
                            j += 1
                        r0 = i - 1 if i > 0 else 0
                        strategy_bear.append({
                            "start": dates[max(i, 0)].isoformat(), "end": dates[j].isoformat(),
                            "ew_drawdown_at_end": float(ew_dd[j]),
                            "strategy_return_in_episode": _period_return(nav, r0, j),
                            "ew_return_in_episode": _period_return(ew, r0, j),
                        })
                        i = j + 1
                    else:
                        i += 1
                out["bear_market_episodes_ew_dd_le_10pct"] = strategy_bear
    # trades / positions / rejections diagnostics
    import contextlib as _ctx

    delisted_set: set[str] = set()
    with _ctx.suppress(Exception):
        delisted_set = set(store.read_dataset("delistings")["symbol"].to_list())
    if trades is not None and trades.height:
        sym_pnl = trades.group_by("symbol").agg(pl.col("realized_pnl").sum().alias("realized_pnl"))
        pnls = [(str(r["symbol"]), float(r["realized_pnl"])) for r in sym_pnl.to_dicts()]
        pnls.sort(key=lambda x: x[1])
        losses = [v for _, v in pnls if v < 0]
        total_abs_loss = sum(abs(x) for x in losses) or 1.0
        out["trade_diagnostics"] = {
            "n_trades": int(trades.height),
            "trade_symbols": int(trades["symbol"].n_unique()),
            "total_realized_pnl": float(trades["realized_pnl"].sum()),
            "worst_single_stock_realized_loss": float(pnls[0][1]) if pnls else None,
            "worst_stock": pnls[0][0] if pnls else None,
            "top5_loss_concentration": float(sum(abs(x) for x in sorted(losses)[:5]) / total_abs_loss) if losses else None,
            "delisted_symbol_trade_rows": int(trades.filter(pl.col("symbol").is_in(list(delisted_set))).height) if delisted_set else 0,
            "selected_delisted_symbol_count": int(len(set(trades["symbol"].to_list()) & delisted_set)) if delisted_set else 0,
            "selected_symbol_count": int(trades["symbol"].n_unique()),
            "delisted_rate_among_selected": (len(set(trades["symbol"].to_list()) & delisted_set) / max(1, trades["symbol"].n_unique())) if delisted_set else None,
        }
    if positions is not None and positions.height:
        pos_syms = set(positions["symbol"].unique().to_list())
        out.setdefault("trade_diagnostics", {})["position_symbols"] = len(pos_syms)
        out["trade_diagnostics"]["held_delisted_symbol_count"] = len(pos_syms & delisted_set)
        out["trade_diagnostics"]["held_delisted_rate"] = len(pos_syms & delisted_set) / max(1, len(pos_syms))
        if "stale_days" in positions.columns:
            out["trade_diagnostics"]["position_rows_stale_gt_0"] = int(positions.filter(pl.col("stale_days") > 0).height)
        if "delisted_frozen" in positions.columns:
            out["trade_diagnostics"]["position_rows_delisted_frozen"] = int(positions.filter(pl.col("delisted_frozen")).height)
    if rejected is not None and rejected.height:
        reasons = {str(r["reason"]): int(r["n"]) for r in rejected.group_by("reason").agg(pl.len().alias("n")).to_dicts()}
        total = int(rejected.height)
        out["rejection_diagnostics"] = {
            "total": total, "by_reason": reasons,
            "limit_down_rate": reasons.get("limit_down", 0) / total,
            "limit_up_rate": reasons.get("limit_up", 0) / total,
            "suspended_rate": (reasons.get("suspended_zero_volume", 0) + reasons.get("missing_bar", 0)) / total,
            "delisted_no_bar_rate": reasons.get("delisted_no_bar", 0) / total,
        }
    # per-stock contribution: realized pnl + final unrealized pnl
    if trades is not None and trades.height:
        realized = {r["symbol"]: float(r["realized_pnl"]) for r in trades.group_by("symbol").agg(pl.col("realized_pnl").sum()).to_dicts()}
        unreal = {}
        if positions is not None and positions.height:
            last_date = positions["date"].max()
            last = positions.filter(pl.col("date") == last_date)
            unreal = {r["symbol"]: float(r["unrealized_pnl"] or 0.0) for r in last.select("symbol", "unrealized_pnl").to_dicts()}
        total_by_sym = {}
        for s in set(realized) | set(unreal):
            total_by_sym[s] = realized.get(s, 0.0) + unreal.get(s, 0.0)
        vals = sorted(total_by_sym.items(), key=lambda kv: -kv[1])
        total_pos = sum(v for _, v in vals if v > 0) or 1.0
        top10 = sum(v for _, v in vals[:10] if v > 0)
        top50 = sum(v for _, v in vals[:50] if v > 0)
        out["per_stock_contribution"] = {
            "total_pnl_including_unrealized": float(sum(total_by_sym.values())),
            "top10_positive_contribution_share": top10 / total_pos,
            "top50_positive_contribution_share": top50 / total_pos,
            "best_stock": vals[0] if vals else None,
            "worst_stock": vals[-1] if vals else None,
            "cumulative_return_ex_best_stock_ex_post": None,
            "note": "per-stock P&L = realized_pnl from trades + final unrealized_pnl; ex-best-stock removal is EX-POST only",
        }
        if vals:
            total_other = sum(total_by_sym.values()) - vals[0][1]
            out["per_stock_contribution"]["pnl_excluding_best_stock"] = float(total_other)
            out["per_stock_contribution"]["final_nav_ex_best_stock_approx"] = float(nav[-1] - vals[0][1])
            out["per_stock_contribution"]["cumulative_return_ex_best_stock_ex_post"] = float((nav[-1] - vals[0][1]) / nav[0] - 1.0) if nav[0] > 0 else None
    # overnight vs intraday decomposition using positions weights and bars
    try:
        if positions is not None and positions.height:
            syms = sorted(positions["symbol"].unique().to_list())
            start = min(dates)
            end = max(dates)
            from quantlab.data.portal import DataPortal

            portal = DataPortal(store)
            bars = portal.bars(syms, start, end)
            if bars is not None and bars.height:
                bars = bars.with_columns(pl.col("date").cast(pl.Date)).sort(["symbol", "date"])
                # pivot opens/closes per date/symbol
                op = bars.pivot(values="open", index="date", on="symbol", aggregate_function="first").sort("date")
                cl = bars.pivot(values="close", index="date", on="symbol", aggregate_function="first").sort("date")
                date_list = [d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d)[:10]) for d in op["date"].to_list()]
                colmap = {c: c for c in op.columns if c != "date"}
                pos_piv = positions.select(["date", "symbol", "weight"]).with_columns(pl.col("date").cast(pl.Date))
                w_piv = pos_piv.pivot(values="weight", index="date", on="symbol", aggregate_function="first").sort("date")
                w_dates = [d if isinstance(d, dt.date) else dt.date.fromisoformat(str(d)[:10]) for d in w_piv["date"].to_list()]
                w_by_date = {d: w_piv.row(i) for i, d in enumerate(w_dates)}
                w_cols = list(w_piv.columns)
                ov_contrib = []
                id_contrib = []
                for i in range(1, len(date_list)):
                    d_prev = date_list[i - 1]
                    wrow = w_by_date.get(d_prev)
                    if wrow is None:
                        continue
                    wmap = {w_cols[j]: float(wrow[j] or 0.0) for j in range(1, len(w_cols))}
                    o_cur = {c: _num(op[c][i]) for c in colmap}
                    c_cur = {c: _num(cl[c][i]) for c in colmap}
                    c_prev = {c: _num(cl[c][i - 1]) for c in colmap}
                    ov_sum, id_sum, wsum = 0.0, 0.0, 0.0
                    for s, w in wmap.items():
                        if w <= 0 or s not in o_cur or s not in c_prev:
                            continue
                        if o_cur[s] and c_prev[s] and c_cur[s] and o_cur[s] > 0 and c_prev[s] > 0:
                            ov = o_cur[s] / c_prev[s] - 1.0
                            idr = c_cur[s] / o_cur[s] - 1.0
                            ov_sum += w * ov
                            id_sum += w * idr
                            wsum += w
                    if wsum > 0:
                        ov_contrib.append(ov_sum)
                        id_contrib.append(id_sum)
                if ov_contrib:
                    out["overnight_intraday_decomposition"] = {
                        "n_days": len(ov_contrib),
                        "mean_daily_overnight_weighted_return": float(np.mean(ov_contrib)),
                        "mean_daily_intraday_weighted_return": float(np.mean(id_contrib)),
                        "sum_overnight_contribution": float(np.sum(ov_contrib)),
                        "sum_intraday_contribution": float(np.sum(id_contrib)),
                        "overnight_share_of_sum_abs": float(abs(np.sum(ov_contrib)) / (abs(np.sum(ov_contrib)) + abs(np.sum(id_contrib)) + 1e-12)),
                        "note": "approximate from previous-day positions weight * (open_t/close_{t-1}-1) and (close_t/open_t-1); raw prices",
                    }
    except Exception as exc:  # noqa: BLE001
        out["overnight_intraday_decomposition"] = {"status": "UNAVAILABLE", "reason": f"{type(exc).__name__}: {exc}"}
    return out


def diagnose_research(store: Any, research_id: str, *, out_dir: Path | None = None) -> dict[str, Any]:
    root = Path(store.settings.artifacts_dir) / "research" / "phase4_1" / research_id
    rs_path = root / "run_summary.json"
    if not rs_path.exists():
        raise FileNotFoundError(f"run_summary not found: {rs_path}")
    rs = json.loads(rs_path.read_text(encoding="utf-8"))
    rs_art = rs.get("artifact_ids") or {}
    lin = LineageStore(store)
    exp_rows = []
    exps = []
    try:
        exps_p = root / "experiments.json"
        if exps_p.exists():
            exps = json.loads(exps_p.read_text(encoding="utf-8")).get("experiments") or []
    except Exception:  # noqa: BLE001
        exps = []
    seen = set()
    for row in exps:
        aid = row.get("artifact_id") or ((row.get("experiment_id") and rs_art.get(f"experiment.{row.get('experiment_id')}")) or None)
        if not aid or (row.get("name"), row.get("period")) in seen:
            continue
        seen.add((row.get("name"), row.get("period")))
        try:
            rec = lin.get_content(aid)
        except Exception:  # noqa: BLE001
            continue
        exp_rows.append({"artifact_id": aid, **diagnose_experiment(store, lin, rec)})
    payload = {
        "schema": "quantlab.phase6_study_diagnostics.v1",
        "research_id": research_id,
        "run_summary": {k: rs.get(k) for k in ("research_id", "status", "elapsed_seconds", "peak_memory_mb", "nodes_cached", "nodes_computed", "quality_gate_summary", "acceptance", "results_summary")},
        "experiment_diagnostics": exp_rows,
        "note": "generic post-hoc diagnostics from Spec V2 lineage artifacts; extreme-day/stock removal is EX-POST only, not tradable",
    }
    out = out_dir or (Path(store.settings.artifacts_dir) / "research" / "phase6" / "studies")
    out.mkdir(parents=True, exist_ok=True)
    p = out / f"{research_id}_diagnostics.json"
    p.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    return {"diagnostics": str(p), "research_id": research_id, "n_experiments": len(exp_rows), "quality_gate_summary": rs.get("quality_gate_summary"), "acceptance": rs.get("acceptance")}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--research-id", required=True)
    ap.add_argument("--out-dir", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    store = DataStore(Settings())
    store.init()
    res = diagnose_research(store, args.research_id, out_dir=Path(args.out_dir) if args.out_dir else None)
    print(json.dumps(res, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
