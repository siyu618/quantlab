"""Phase 3.5 experiment matrix — Group E optimization with fixed Alpha.

Fixed Alpha = C3 family-equal-weight walk-forward combined score (identical
across all E methods).  Each method produces PIT per-signal-date target weights
which are executed by the shared portfolio engine (costs, lots, limits,
suspension, accounting).  Target weights (continuous) and actual fills differ;
diagnostics record constraint status, fallback/infeasibility and target-vs-actual.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from collections import Counter

import numpy as np
import polars as pl

from quantlab.data.remediation import load_overlay
from quantlab.experiments.batch import BatchContext
from quantlab.experiments.phase33 import _base, load_phase33_config
from quantlab.experiments.phase35_alpha_pipeline import (
    RISK_CACHE,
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
    clean,
    summarize_backtest,
    write_json,
)
from quantlab.optimization import (
    AlphaRankWeightOptimizer,
    EqualWeightOptimizer,
    InverseVolatilityOptimizer,
    MeanVarianceOptimizer,
    MinimumVarianceOptimizer,
    RiskConstrainedAlphaOptimizer,
    RiskParityOptimizer,
    TransactionCostAwareOptimizer,
)
from quantlab.optimization.base import OptimizationProblem, PortfolioConstraints
from quantlab.optimization.cost_model import TransactionCostModel
from quantlab.risk.base import RiskModelSpec
from quantlab.risk.factor_risk import (
    estimate_factor_return_history,
    fit_risk_model_from_history,
)
from quantlab.storage.store import DataStore, Settings
from quantlab.universe.calendar import TradingCalendar

MAT = EXP_DIR / "matrix"
RUNS = MAT / "runs"
NAV = MAT / "nav"
TARGETS = MAT / "targets_e"
TARGETS.mkdir(parents=True, exist_ok=True)

METHODS = [
    ("E1_equal_weight", "equal_weight"),
    ("E2_alpha_rank_weight", "alpha_rank_weight"),
    ("E3_inverse_volatility", "inverse_volatility"),
    ("E4_minimum_variance", "minimum_variance"),
    ("E5_mean_variance", "mean_variance"),
    ("E6_risk_parity", "risk_parity"),
    ("E7_risk_constrained_alpha", "risk_constrained_alpha"),
    ("E8_transaction_cost_aware", "transaction_cost_aware"),
]


def _optimizer(name: str):
    if name == "equal_weight":
        return EqualWeightOptimizer(top_n=30)
    if name == "alpha_rank_weight":
        return AlphaRankWeightOptimizer(top_n=30)
    if name == "inverse_volatility":
        return InverseVolatilityOptimizer(top_n=30)
    if name == "minimum_variance":
        return MinimumVarianceOptimizer()
    if name == "mean_variance":
        return MeanVarianceOptimizer()
    if name == "risk_parity":
        return RiskParityOptimizer()
    if name == "risk_constrained_alpha":
        return RiskConstrainedAlphaOptimizer()
    if name == "transaction_cost_aware":
        return TransactionCostAwareOptimizer()
    raise ValueError(name)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--methods", default="")
    args = ap.parse_args()
    only = {m.strip() for m in args.methods.split(",") if m.strip()}
    exp = load_phase33_config()
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    overlay = load_overlay(OVERLAY_PATH)
    t_all = time.time()
    print("loading panel...", flush=True)
    panel = load_panel_for_phase35(store, progress=print)
    candidates = candidate_factors_from_screening()
    dataset = build_alpha_dataset(panel, candidates, horizon=5)
    alpha_file = SCORE_DIR / "C3_family_equal_weight.npz"
    if not alpha_file.exists():
        raise RuntimeError("C3_family_equal_weight scores missing; run scripts/phase35_run_matrix_cd.py first")
    alpha_npz = np.load(alpha_file, allow_pickle=True)
    alpha_scores = alpha_npz["scores"].astype(np.float64)
    date_indices = alpha_npz["date_indices"].astype(np.int64)
    alpha_dates = [dataset.dates[int(i)] for i in date_indices]
    print(f"fixed Alpha C3 test dates: {len(date_indices)} ({alpha_dates[0]}..{alpha_dates[-1]})", flush=True)
    print("computing/reusing PIT risk exposures...", flush=True)
    risk_cache = compute_risk_features(panel, dataset.dates)
    exposures = risk_forecast_panel_from_cache(panel, dataset.dates, risk_cache)
    print("estimating factor return history (weekly OLS)...", flush=True)
    t0 = time.time()
    history = estimate_factor_return_history(panel, exposures)
    print(f"factor history: {len(history.dates)} weeks, k={len(history.factor_names)} ({time.time()-t0:.1f}s)", flush=True)
    RISK_CACHE.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        RISK_CACHE / "factor_history.npz",
        dates=np.array([str(d) for d in history.dates], dtype=object),
        factor_names=np.array(list(history.factor_names), dtype=object),
        factor_returns=history.factor_returns,
        residuals=history.residuals,
        row_counts=np.array(history.row_counts),
    )
    print("saved factor history cache", flush=True)
    cal = TradingCalendar(tuple(panel.calendar))
    # engine context
    ctx = BatchContext(
        store,
        start_date=dt.date(2019, 7, 1),
        end_date=dt.date(2025, 12, 31),
        warmup_calendar_days=250,
        benchmark_index="000905",
        float_shares_overlay=overlay,
    )
    sym_to_col = {s: i for i, s in enumerate(dataset.symbols)}
    spec = RiskModelSpec()
    rows: list[dict] = []
    for run_id, method in METHODS:
        if only and run_id not in only and method not in only:
            continue
        rec_path = RUNS / f"{run_id}.json"
        if rec_path.exists() and not args.force:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
            rows.append(rec)
            print("reuse", run_id, flush=True)
            continue
        target_path = TARGETS / f"{run_id}.parquet"
        diag_path = TARGETS / f"{run_id}_diagnostics.json"
        if target_path.exists() and diag_path.exists() and not args.force:
            target_panel = pl.read_parquet(target_path)
            opt_diag = json.loads(diag_path.read_text(encoding="utf-8"))
            print(f"reuse target panel {run_id} rows={target_panel.height}", flush=True)
        else:
            t0 = time.time()
            prev_target: dict[str, float] = {}
            records: list[dict] = []
            status_counts: Counter = Counter()
            fallback_reasons: Counter = Counter()
            n_pos_list: list[int] = []
            vol_list: list[float] = []
            turn_list: list[float] = []
            sum_list: list[float] = []
            constraint_violation_counts: Counter = Counter()
            n_rebal = 0
            cost_model = TransactionCostModel(
                commission_rate=0.0003,
                min_commission=5.0,
                stamp_duty_rate=0.0005,
                transfer_fee_rate=0.00001,
                slippage_bps=5.0,
                impact_coefficient=0.0,
                capital=1_000_000.0,
            )
            for j, (date_idx, sig_date) in enumerate(zip(date_indices, alpha_dates, strict=True)):
                ii = int(date_idx)
                row = int(dataset.rows[ii])
                elig = dataset.eligible[ii]
                a = alpha_scores[j]
                finite = elig & np.isfinite(a)
                cols = np.flatnonzero(finite)
                if len(cols) == 0:
                    continue
                order = cols[np.lexsort((cols, -a[cols]))]
                top_cols = order[: min(50, len(order))]
                cand_cols = list(top_cols.tolist())
                # include previous holdings (tradeable or frozen) so optimizer can hold/sell
                row_ord = panel.calendar[row].toordinal()
                prev_items = sorted(prev_target.items(), key=lambda kv: -kv[1])
                for sym, w in prev_items[:120]:
                    c = sym_to_col.get(sym)
                    if c is None or w <= 1e-8:
                        continue
                    # delisted holdings are settled by the engine -> not a live holding
                    if int(panel.delist_date_ord[c]) <= row_ord:
                        continue
                    if c not in cand_cols and exposures.has_date(sig_date):
                        cand_cols.append(c)
                cand_cols = np.asarray(sorted(set(cand_cols)), dtype=np.int64)
                if len(cand_cols) == 0:
                    continue
                fc_full = fit_risk_model_from_history(
                    history, exposures, sig_date, spec=spec, factor_cov_method="ledoit_wolf"
                )
                fc = fc_full.subset(cand_cols)
                tradable_row = panel.tradable[row]
                tradeable = tradable_row[cand_cols].astype(bool)
                prev_vec = np.array(
                    [float(prev_target.get(dataset.symbols[int(c)], 0.0)) for c in cand_cols],
                    dtype=np.float64,
                )
                frozen = np.where(tradeable, 0.0, prev_vec)
                # ADV20 (CNY) for liquidity caps / cost model
                lo = max(0, row - 19)
                amt_slice = panel.amount[lo : row + 1, cand_cols].astype(np.float64)
                amt_slice = np.where(np.isfinite(amt_slice) & (amt_slice > 0), amt_slice, np.nan)
                with np.errstate(all="ignore"):
                    adv = np.nanmean(amt_slice, axis=0)
                adv = np.where(np.isfinite(adv), adv, 0.0)
                alpha_vec = np.where(np.isfinite(a[cand_cols]), a[cand_cols], np.nan)
                # constraints
                if method == "risk_constrained_alpha":
                    cons = PortfolioConstraints(
                        max_weight=0.10,
                        min_positions=10,
                        max_positions=50,
                        cash_reserve=0.01,
                        max_portfolio_vol=0.35,
                        allow_fallback=True,
                        fallback_method="equal_weight",
                    )
                else:
                    cons = PortfolioConstraints(
                        max_weight=0.10,
                        min_positions=10,
                        max_positions=50,
                        cash_reserve=0.01,
                        allow_fallback=True,
                        fallback_method="equal_weight",
                    )
                # constraints with frozen positions: pass frozen as nontradeable prev weights
                problem = OptimizationProblem(
                    symbols=[dataset.symbols[int(c)] for c in cand_cols],
                    alpha=alpha_vec,
                    forecast=fc,
                    prev_weights=prev_vec,
                    constraints=cons,
                    frozen_weights=frozen,
                    tradeable_mask=tradeable,
                    adv20=adv,
                    capital=1_000_000.0,
                    risk_aversion=1.0,
                    turnover_aversion=0.01 if method == "transaction_cost_aware" else 0.0,
                    cost_model=cost_model if method == "transaction_cost_aware" else None,
                )
                opt = _optimizer(method)
                res = opt.optimize(problem)
                status_counts[res.status] += 1
                for r in res.infeasibility_reasons:
                    fallback_reasons[str(r)] += 1
                chk = res.constraint_check or {}
                for v in chk.get("violations") or []:
                    constraint_violation_counts[str(v).split(":")[0]] += 1
                m = chk.get("metrics") or {}
                n_pos_list.append(int(m.get("n_positions") or int((res.weights > 1e-8).sum())))
                vol_list.append(float(m.get("portfolio_vol") or 0.0))
                turn_list.append(float(m.get("one_way_turnover") or 0.0))
                sum_list.append(float(res.weights.sum()))
                new_target = {}
                for sym, w in zip(problem.symbols, res.weights, strict=True):
                    if w > 1e-8:
                        new_target[sym] = float(w)
                        records.append(
                            {
                                "date": sig_date,
                                "symbol": sym,
                                "target_weight": float(w),
                            }
                        )
                prev_target = new_target
                n_rebal += 1
                if (j + 1) % 25 == 0 or j + 1 == len(date_indices):
                    print(
                        f"[{run_id}] {j+1}/{len(date_indices)} rebalances; status={dict(status_counts)} "
                        f"n_pos_avg={np.mean(n_pos_list):.1f} ({time.time()-t0:.1f}s)",
                        flush=True,
                    )
            target_panel = (
                pl.DataFrame(records, schema={"date": pl.Date, "symbol": pl.String, "target_weight": pl.Float64})
                if records
                else pl.DataFrame(schema={"date": pl.Date, "symbol": pl.String, "target_weight": pl.Float64})
            )
            target_panel.write_parquet(target_path)
            opt_diag = {
                "method": method,
                "constraints": {
                    "long_only": cons.long_only,
                    "max_weight": cons.max_weight,
                    "min_weight": cons.min_weight,
                    "cash_reserve": cons.cash_reserve,
                    "min_positions": cons.min_positions,
                    "max_portfolio_vol": cons.max_portfolio_vol,
                    "max_positions": cons.max_positions,
                    "max_industry_weight": cons.max_industry_weight,
                    "max_style_exposure": cons.max_style_exposure,
                    "max_turnover": cons.max_turnover,
                },
                "n_rebalances": n_rebal,
                "status_counts": dict(status_counts),
                "fallback_reason_top": dict(fallback_reasons.most_common(20)),
                "constraint_violation_counts": dict(constraint_violation_counts),
                "avg_n_positions": float(np.mean(n_pos_list)) if n_pos_list else None,
                "avg_portfolio_vol_forecast": float(np.mean(vol_list)) if vol_list else None,
                "avg_one_way_turnover_target": float(np.mean(turn_list)) if turn_list else None,
                "avg_target_weight_sum": float(np.mean(sum_list)) if sum_list else None,
                "target_rows": int(target_panel.height),
                "candidate_pool": "top 50 alpha candidates union previous holdings (PIT)",
                "risk_aversion": 1.0,
                "turnover_aversion": 0.01 if method == "transaction_cost_aware" else 0.0,
                "cost_model": cost_model.__dict__ if method == "transaction_cost_aware" else None,
                "elapsed_seconds": round(time.time() - t0, 2),
                "note": (
                    "Optimizer target weights are continuous; engine applies lots, limits, suspension, cash and costs so actual fills differ. "
                    "Previous target weights approximate current holdings for turnover/frozen logic (non-tradeable previous holdings frozen at signal date)."
                ),
            }
            write_json(diag_path, clean(opt_diag))
        # engine backtest with target weight panel
        first_signal = alpha_dates[0]
        next_day = cal.next_trading_day(first_signal)
        cfg = _base(
            exp,
            strategy="optimized_weights",
            factor="",
            top_n=30,
            start_date=next_day,
            end_date=dt.date(2025, 12, 31),
        )
        try:
            t1 = time.time()
            res = ctx.run_backtest(
                cfg,
                factor_window_mode="trading_days",
                factor_max_calendar_span=None,
                target_weight_panel=target_panel,
            )
            summary = summarize_backtest(
                run_id,
                "E",
                run_id,
                res,
                nav_dir=NAV,
                extra={
                    "model_type": "portfolio_optimization_fixed_alpha_C3",
                    "method": method,
                    "fixed_alpha": "C3_family_equal_weight walk-forward combined scores",
                    "optimization": opt_diag,
                    "config_hash": cfg.config_hash(),
                    "first_signal_date": str(first_signal),
                    "backtest_start_date": str(next_day),
                    "target_weight_rows": int(target_panel.height),
                },
            )
            summary["data_trust_tier"] = "exploratory_walkforward_historical_simulation"
            write_json(rec_path, clean(summary))
            print(
                f"E {run_id}: cum={summary['metrics']['cumulative_return']} "
                f"sharpe={summary['metrics']['sharpe']} mdd={summary['metrics']['max_drawdown']} "
                f"status={opt_diag.get('status_counts')} ({time.time()-t1:.1f}s)",
                flush=True,
            )
            rows.append(summary)
        except Exception as exc:  # noqa: BLE001
            print(f"ERROR E {run_id}: {type(exc).__name__}: {exc}", flush=True)
            rec = {
                "run_id": run_id,
                "group": "E",
                "label": run_id,
                "method": method,
                "error": f"{type(exc).__name__}: {exc}",
                "optimization": opt_diag,
                "data_trust_tier": "exploratory_walkforward_historical_simulation",
            }
            write_json(rec_path, clean(rec))
            rows.append(clean(rec))
    write_json(MAT / "group_e.json", clean({"group": "E", "rows": rows, "n_runs": len(rows), "fixed_alpha": "C3_family_equal_weight"}))
    write_json(MAT / "e_runtime.json", {"elapsed_seconds": round(time.time() - t_all, 2)})
    print(f"Group E done in {time.time()-t_all:.1f}s; rows={len(rows)}", flush=True)


if __name__ == "__main__":
    main()
