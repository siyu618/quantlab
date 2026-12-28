"""Phase 3.5 return attribution for main strategies.

Decomposes each strategy into market-beta/style/industry factor returns,
specific residual (NOT labeled Alpha), trading costs (commission, stamp duty,
transfer fee, slippage), cash drag, rejected-order (unfilled) opportunity proxy
and delisting settlement loss, with explicit reconciliation.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time

import numpy as np
import polars as pl

from quantlab.data.remediation import load_overlay
from quantlab.experiments.batch import BatchContext
from quantlab.experiments.phase33 import _base, load_phase33_config
from quantlab.experiments.phase35_alpha_pipeline import (
    CACHE_DIR,
    SCORE_DIR,
    build_alpha_dataset,
    candidate_factors_from_screening,
    compute_risk_features,
    load_panel_for_phase35,
    risk_forecast_panel_from_cache,
)
from quantlab.experiments.phase35_common import (
    ART,
    DATA,
    EXP_DIR,
    OVERLAY_PATH,
    active_return_metrics,
    clean,
    write_json,
)
from quantlab.risk.factor_risk import estimate_factor_return_history
from quantlab.storage.store import DataStore, Settings
from quantlab.universe.calendar import TradingCalendar

ATTR = EXP_DIR / "attribution"
ATTR.mkdir(parents=True, exist_ok=True)
MAT = EXP_DIR / "matrix"
RUNS = MAT / "runs"
TARGETS = MAT / "targets_e"
TRAIN_START = dt.date(2016, 1, 1)
END = dt.date(2025, 12, 31)

MODELS = [
    "B1_min_float_cap_remediated",
    "C1_equal_weight",
    "C3_family_equal_weight",
    "C4_historical_ic_weight",
    "D2_ridge",
    "E1_equal_weight",
    "E4_minimum_variance",
    "E7_risk_constrained_alpha",
    "E8_transaction_cost_aware",
]


def _build_scores_panel(run_id: str) -> tuple[pl.DataFrame, dt.date, dt.date]:
    d = np.load(SCORE_DIR / f"{run_id}.npz", allow_pickle=True)
    scores = d["scores"].astype(np.float64)
    dates = [dt.date.fromisoformat(str(x)) for x in d["dates"].tolist()]
    symbols = list(np.load(CACHE_DIR / "symbols.npy", allow_pickle=True).tolist())
    rows_d, rows_s, rows_v = [], [], []
    for j, date in enumerate(dates):
        sc = scores[j]
        cols = np.flatnonzero(np.isfinite(sc))
        rows_d.extend([date] * len(cols))
        rows_s.extend([symbols[int(c)] for c in cols])
        rows_v.extend(sc[cols].astype(float).tolist())
    panel = pl.DataFrame({
        "symbol": pl.Series(rows_s, dtype=pl.String),
        "date": pl.Series(rows_d, dtype=pl.Date),
        "factor_value": pl.Series(rows_v, dtype=pl.Float64),
    }).sort(["symbol", "date"])
    return panel, dates[0], dates[-1]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--models", default="")
    args = ap.parse_args()
    only = {m.strip() for m in args.models.split(",") if m.strip()}
    exp = load_phase33_config()
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    overlay = load_overlay(OVERLAY_PATH)
    t_all = time.time()
    print("loading panel for attribution...", flush=True)
    panel = load_panel_for_phase35(store, progress=print)
    candidates = candidate_factors_from_screening()
    dataset = build_alpha_dataset(panel, candidates, horizon=5)
    risk_cache = compute_risk_features(panel, dataset.dates)
    exposures = risk_forecast_panel_from_cache(panel, dataset.dates, risk_cache)
    print("estimating factor history...", flush=True)
    history = estimate_factor_return_history(panel, exposures)
    hist_dates = history.dates
    hist_date_to_idx = {d: i for i, d in enumerate(hist_dates)}
    factor_names = history.factor_names
    sym_to_col = {s: i for i, s in enumerate(panel.symbols)}
    cal = TradingCalendar(tuple(panel.calendar))
    ctx = BatchContext(
        store,
        start_date=TRAIN_START,
        end_date=END,
        warmup_calendar_days=250,
        benchmark_index="000905",
        float_shares_overlay=overlay,
    )

    def _attr_for(
        run_id: str,
        res,
        cfg,
        *,
        weight_mode: str,
        nav_start: dt.date,
    ) -> dict:
        daily = res.daily
        nav = daily["nav"].to_numpy().astype(np.float64)
        dates_daily = daily["date"].to_list()
        nav_by_date = {d: float(v) for d, v in zip(dates_daily, nav, strict=True)}
        avg_nav = float(np.mean(nav)) if len(nav) else 1.0
        initial = float(getattr(cfg, 'initial_capital', 1_000_000.0))
        final = float(nav[-1]) if len(nav) else 1.0
        years = max((dates_daily[-1] - dates_daily[0]).days / 365.25, 1e-6) if len(dates_daily) > 1 else 1.0
        # cost decomposition
        costs = {}
        for col in ("commission", "stamp_duty", "transfer_fee", "slippage_cost"):
            if col in daily.columns:
                costs[col] = float(daily[col].sum())
        total_costs = float(sum(costs.values()))
        cost_drag_total = total_costs / avg_nav if avg_nav > 0 else None
        cost_drag_ann = (cost_drag_total / years) if cost_drag_total is not None else None
        # cash drag: foregone benchmark return on cash
        cash_drag = None
        if "cash_weight" in daily.columns:
            cw = daily["cash_weight"].to_numpy().astype(np.float64)
            ew = daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
            rew = np.zeros_like(ew)
            rew[1:] = ew[1:] / np.where(ew[:-1] > 0, ew[:-1], np.nan) - 1.0
            ok = np.isfinite(rew)
            cash_drag = float(np.sum(cw[ok] * rew[ok])) if ok.any() else None
        # delisting loss
        ca = (res.info or {}).get("corporate_actions") or {}
        delist_loss = ca.get("strategy_delisted_settlement_realized_pnl", ca.get("delisted_settlement_realized_pnl"))
        delist_count = ca.get("strategy_delisted_settlements", ca.get("delisted_settlements"))
        # unfilled orders opportunity proxy
        rejected = res.rejected_orders
        unfilled = {"count": int(rejected.height) if rejected is not None else 0, "notional": 0.0, "opportunity_proxy": 0.0, "by_reason": {}}
        if rejected is not None and rejected.height:
            reason_counts = rejected["reason"].value_counts().to_dicts()
            unfilled["by_reason"] = {str(r["reason"]): int(r["count"]) for r in reason_counts}
            notional_sum = 0.0
            opp = 0.0
            for r in rejected.select(["date", "symbol", "side", "requested_shares", "open_price", "reason"]).to_dicts():
                d = r["date"]
                sym = str(r["symbol"])
                sh = float(r["requested_shares"] or 0)
                px = float(r["open_price"] or 0)
                if sh <= 0 or px <= 0:
                    continue
                notional_sum += sh * px
                row = panel.date_row(d) if isinstance(d, dt.date) else None
                c = sym_to_col.get(sym)
                if row is None or c is None or row + 1 >= panel.n_days:
                    continue
                p0 = panel.adj_close[row, c]
                p1 = panel.adj_close[row + 1, c]
                if np.isfinite(p0) and np.isfinite(p1) and p0 > 0:
                    nxt = float(p1 / p0 - 1.0)
                    if str(r["side"]).upper() == "BUY" and nxt > 0:
                        opp += sh * px * nxt
                    elif str(r["side"]).upper() == "SELL" and nxt < 0:
                        # delayed sale would have avoided loss (negative opportunity cost = benefit avoided? report signed price move)
                        opp += sh * px * nxt
            unfilled["notional"] = notional_sum
            unfilled["opportunity_proxy"] = opp
        # factor return attribution using actual position weights at exposure dates
        pos = res.positions
        weights_by_date: dict[dt.date, np.ndarray] = {}
        if pos is not None and pos.height:
            for d, sub in pos.select(["date", "symbol", "weight"]).partition_by("date", as_dict=True).items():
                dd = d[0] if isinstance(d, tuple) else d
                w = np.zeros(panel.n_syms, dtype=np.float64)
                for s, wt in zip(sub["symbol"].to_list(), sub["weight"].to_list(), strict=True):
                    c = sym_to_col.get(str(s))
                    if c is not None and wt is not None:
                        w[c] = float(wt)
                weights_by_date[dd] = w
        elif res.signals is not None and res.signals.height:
            sel = res.signals.filter(pl.col("selected") == True)  # noqa: E712
            for d, sub in sel.select(["date", "symbol", "target_weight"]).partition_by("date", as_dict=True).items():
                dd = d[0] if isinstance(d, tuple) else d
                w = np.zeros(panel.n_syms, dtype=np.float64)
                for s, wt in zip(sub["symbol"].to_list(), sub["target_weight"].to_list(), strict=True):
                    c = sym_to_col.get(str(s))
                    if c is not None and wt is not None:
                        w[c] = float(wt)
                weights_by_date[dd] = w
        # periods between consecutive exposure-grid dates that have both weights and next factor return
        period_rows = []
        contrib_by_factor = {n: 0.0 for n in factor_names}
        style_sum = industry_sum = market_sum = 0.0
        exposure_acc = {n: [] for n in factor_names}
        n_periods = 0
        realized_sum = 0.0
        factor_sum = 0.0
        specific_sum = 0.0
        for k in range(1, len(dataset.dates)):
            d_prev = dataset.dates[k - 1]
            d_cur = dataset.dates[k]
            if d_prev not in weights_by_date:
                continue
            idx_cur = hist_date_to_idx.get(d_cur)
            if idx_cur is None:
                continue
            # exposure at d_prev
            if not exposures.has_date(d_prev):
                continue
            X = np.hstack([np.ones((panel.n_syms, 1)), exposures.matrix(d_prev)])
            w = weights_by_date[d_prev]
            if w.sum() <= 0:
                continue
            fe = X.T @ w
            f = history.factor_returns[idx_cur]
            comp = fe * f
            factor_ret = float(comp.sum())
            # realized nav return between d_prev and d_cur (nearest available nav dates)
            d1 = d_prev if d_prev in nav_by_date else max([d for d in nav_by_date if d <= d_prev], default=None)
            d2 = d_cur if d_cur in nav_by_date else max([d for d in nav_by_date if d <= d_cur], default=None)
            if d1 is None or d2 is None or d2 <= d1 or d1 not in nav_by_date or d2 not in nav_by_date:
                continue
            r_real = nav_by_date[d2] / nav_by_date[d1] - 1.0 if nav_by_date[d1] > 0 else None
            if r_real is None or not np.isfinite(r_real):
                continue
            specific = r_real - factor_ret
            realized_sum += r_real
            factor_sum += factor_ret
            specific_sum += specific
            n_periods += 1
            for name, val in zip(factor_names, comp, strict=True):
                contrib_by_factor[name] += float(val)
                exposure_acc[name].append(float(fe[factor_names.index(name)]))
            period_rows.append(
                {
                    "start": str(d_prev),
                    "end": str(d_cur),
                    "realized_return": float(r_real),
                    "factor_return": factor_ret,
                    "specific_return": float(specific),
                    "market_factor_contribution": float(comp[0]),
                }
            )
        factor_exposure_avg = {
            n: (float(np.mean(v)) if v else None) for n, v in exposure_acc.items()
        }
        for n, v in contrib_by_factor.items():
            if n == "market":
                market_sum += v
            elif n.startswith("industry:"):
                industry_sum += v
            else:
                style_sum += v
        # realized compound vs additive sum
        if n_periods > 0 and period_rows:
            prod = 1.0
            for pr in period_rows:
                prod *= 1.0 + pr["realized_return"]
            compounded = prod - 1.0
        else:
            compounded = None
        # CAPM beta vs EW from daily
        active = active_return_metrics(daily)
        beta_ew = None
        if "benchmark_ew_nav" in daily.columns and daily.height > 10:
            ew = daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
            rs = np.zeros_like(nav)
            rb = np.zeros_like(ew)
            rs[1:] = nav[1:] / np.where(nav[:-1] > 0, nav[:-1], np.nan) - 1.0
            rb[1:] = ew[1:] / np.where(ew[:-1] > 0, ew[:-1], np.nan) - 1.0
            ok = np.isfinite(rs) & np.isfinite(rb)
            if ok.sum() > 10 and np.var(rb[ok], ddof=1) > 0:
                beta_ew = float(np.cov(rs[ok], rb[ok])[0, 1] / np.var(rb[ok], ddof=1))
        # gross/net alpha vs EW compounded
        ew = daily["benchmark_ew_nav"].to_numpy().astype(np.float64)
        bench_total = float(ew[-1] / ew[0] - 1.0) if len(ew) > 1 and ew[0] > 0 else None
        net_total = float(final / initial - 1.0) if initial > 0 else None
        gross_est = (net_total + cost_drag_total) if net_total is not None and cost_drag_total is not None else None
        nav0_ratio = float(nav[-1] / nav[0] - 1.0) if len(nav) > 1 and nav[0] > 0 else None
        attributed_gap = (
            float(nav0_ratio - compounded)
            if nav0_ratio is not None and compounded is not None
            else None
        )
        reconciliation = {
            "portfolio_compounded_realized": compounded,
            "nav_first_to_last_return": nav0_ratio,
            "net_total_from_initial_capital": net_total,
            "unattributed_first_week_and_tail_gap": attributed_gap,
            "initial_day_gap": (
                float(net_total - nav0_ratio) if net_total is not None and nav0_ratio is not None else None
            ),
            "total_reconciliation_gap": (
                float(net_total - compounded)
                if net_total is not None and compounded is not None
                else None
            ),
            "sum_realized_simple_returns": float(realized_sum),
            "sum_factor_returns": float(factor_sum),
            "sum_specific_returns": float(specific_sum),
            "additivity_error": float(abs(factor_sum + specific_sum - realized_sum)),
            "note": (
                "Factor/specific totals in the factor_attribution block are ADDITIVE simple sums of weekly "
                "returns, not compounded returns. Net return is measured from initial capital (1,000,000). "
                "Attribution periods start on the first available position signal date after the first execution "
                "day and end before the last days without a next exposure date, so: "
                "total_reconciliation_gap = net_total - compounded_attributed = "
                "unattributed_first_week_and_tail_gap (nav first->last minus compounded attributed periods, "
                "including excluded first week/tail) + initial_day_gap (net_total minus nav first->last, first-day "
                "execution/mark-to-market). Additive sums reconcile exactly to additive realized sum (additivity_error ~0); "
                "compounding interaction explains the difference between additive and compounded."
            ),
        }
        return clean({
            "schema": "phase3_5_attribution_model_v1",
            "run_id": run_id,
            "config_hash": cfg.config_hash(),
            "window": {"start": str(dates_daily[0]), "end": str(dates_daily[-1]), "n_days": len(dates_daily)},
            "weight_mode": weight_mode,
            "performance": {
                "net_total_return": net_total,
                "benchmark_ew_total_return": bench_total,
                "net_alpha_vs_ew": (net_total - bench_total) if net_total is not None and bench_total is not None else None,
                "gross_total_return_est": gross_est,
                "gross_alpha_vs_ew_est": (gross_est - bench_total) if gross_est is not None and bench_total is not None else None,
                "annualized_cost_drag": cost_drag_ann,
                "active_metrics": active,
                "beta_to_ew": beta_ew,
            },
            "cost_attribution": {
                "components": costs,
                "total_costs_cny": total_costs,
                "cost_drag_total_fraction": cost_drag_total,
                "cost_drag_annualized_fraction": cost_drag_ann,
            },
            "cash_drag_opportunity": cash_drag,
            "unfilled_orders_proxy": unfilled,
            "delisting_loss": {"realized_pnl": delist_loss, "settlement_count": delist_count},
            "factor_attribution": {
                "n_periods": n_periods,
                "factor_names": list(factor_names),
                "market_beta_contribution": market_sum,
                "style_contribution": style_sum,
                "industry_contribution": industry_sum,
                "total_factor_contribution": factor_sum,
                "specific_residual_contribution": specific_sum,
                "by_factor": contrib_by_factor,
                "average_exposures": factor_exposure_avg,
                "periods": period_rows,
            },
            "reconciliation": reconciliation,
            "interpretation": (
                "Specific residual is unexplained return after style/industry exposures and is NOT Alpha; "
                "costs, cash drag, unfilled opportunity and delisting losses are reported separately. "
                "Factor decomposition uses actual daily position weights at weekly exposure dates; "
                "unfilled opportunity cost is a next-day-return proxy, not a counterfactual backtest."
            ),
        })

    rows: list[dict] = []
    for run_id in MODELS:
        if only and run_id not in only:
            continue
        out_path = ATTR / f"{run_id}.json"
        if out_path.exists() and not args.force:
            d = json.loads(out_path.read_text(encoding="utf-8"))
            rows.append(d)
            print("reuse", run_id, flush=True)
            continue
        t0 = time.time()
        try:
            if run_id.startswith("B"):
                cfg = _base(
                    exp,
                    strategy="single_factor_bottom",
                    factor="float_market_cap",
                    top_n=30,
                    start_date=TRAIN_START,
                    end_date=END,
                )
                res = ctx.run_backtest(cfg, factor_window_mode="trading_days", factor_max_calendar_span=None)
                weight_mode = "actual_positions_daily"
            elif run_id.startswith(("C", "D")):
                sp, first_sig, last_sig = _build_scores_panel(run_id)
                next_day = cal.next_trading_day(first_sig)
                cfg = _base(
                    exp,
                    strategy="single_factor_top",
                    factor="reversal_20",
                    top_n=30,
                    start_date=next_day,
                    end_date=END,
                )
                res = ctx.run_backtest(
                    cfg, factor_window_mode="trading_days", factor_max_calendar_span=None, factor_override_panel=sp
                )
                weight_mode = "actual_positions_daily"
            else:
                target_path = TARGETS / f"{run_id}.parquet"
                if not target_path.exists():
                    raise RuntimeError(f"target panel missing for {run_id}")
                tp = pl.read_parquet(target_path)
                first_sig = tp["date"].min()
                next_day = cal.next_trading_day(first_sig)
                cfg = _base(
                    exp,
                    strategy="optimized_weights",
                    factor="",
                    top_n=30,
                    start_date=next_day,
                    end_date=END,
                )
                res = ctx.run_backtest(
                    cfg, factor_window_mode="trading_days", factor_max_calendar_span=None, target_weight_panel=tp
                )
                weight_mode = "actual_positions_daily"
            rec = _attr_for(run_id, res, cfg, weight_mode=weight_mode, nav_start=cfg.start_date)
            write_json(out_path, rec)
            rows.append(rec)
            print(
                f"ATTR {run_id}: net={rec['performance']['net_total_return']} "
                f"factor={rec['factor_attribution']['total_factor_contribution']} "
                f"specific={rec['factor_attribution']['specific_residual_contribution']} "
                f"costs={rec['cost_attribution']['total_costs_cny']} ({time.time()-t0:.1f}s)",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR ATTR {run_id}: {type(exc).__name__}: {exc}", flush=True)
            rec = {"run_id": run_id, "error": f"{type(exc).__name__}: {exc}"}
            write_json(out_path, clean(rec))
            rows.append(rec)
    write_json(ATTR / "attribution.json", clean({
        "schema": "phase3_5_attribution_all_v1",
        "research_stage": "exploratory",
        "models": {r.get("run_id"): r for r in rows},
        "n_models": len(rows),
        "elapsed_seconds": round(time.time() - t_all, 2),
    }))
    print("attribution done", len(rows), flush=True)


if __name__ == "__main__":
    main()
