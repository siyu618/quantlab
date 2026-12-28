"""Phase 3.5 experiment matrix — Group C (multi-factor) & Group D (ML alpha).

Walk-forward rolling 3y/6m/6m (purged, 5d embargo) on weekly signal dates; factor
selection, directions, weights and ML scalers use training-window data only.
Test-window scores are stitched and backtested in one continuous engine run.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time

import numpy as np

from quantlab.alpha.prediction import scores_to_factor_panel
from quantlab.data.remediation import load_overlay
from quantlab.experiments.batch import BatchContext
from quantlab.experiments.phase33 import load_phase33_config
from quantlab.experiments.phase35_alpha_pipeline import (
    DEFAULT_SELECTION,
    RISK_CACHE,
    SCORE_DIR,
    WF_DIR,
    build_alpha_dataset,
    build_selection_cache,
    candidate_factors_from_screening,
    compute_risk_features,
    load_panel_for_phase35,
    make_splits,
    market_state_features,
    precompute_weekly_ic,
    run_scores_backtest,
    selection_callback,
)
from quantlab.experiments.phase35_common import (
    ART,
    DATA,
    EXP_DIR,
    OVERLAY_PATH,
    clean,
    write_json,
)
from quantlab.storage.store import DataStore, Settings
from quantlab.universe.calendar import TradingCalendar
from quantlab.validation.walk_forward import WalkForwardTrainer

MAT = EXP_DIR / "matrix"
RUNS = MAT / "runs"

C_MODELS = [
    ("C1_equal_weight", "equal_weight"),
    ("C2_equal_rank", "equal_rank"),
    ("C3_family_equal_weight", "family_equal_weight"),
    ("C4_historical_ic_weight", "historical_ic_weight"),
    ("C5_historical_icir_weight", "historical_icir_weight"),
    ("C6_covariance_adjusted", "covariance_adjusted"),
    ("C7_orthogonalized", "orthogonalized"),
]
D_MODELS = [
    ("D1_linear", "linear"),
    ("D2_ridge", "ridge"),
    ("D3_lasso", "lasso"),
    ("D4_elastic_net", "elastic_net"),
    ("D5_lightgbm", "lightgbm"),
]


def _save_scores(run_id: str, dataset, res: dict) -> None:
    SCORE_DIR.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        SCORE_DIR / f"{run_id}.npz",
        scores=res["scores"].astype(np.float32),
        date_indices=np.asarray(res["date_indices"], dtype=np.int64),
        dates=np.array([str(dataset.dates[int(i)]) for i in res["date_indices"]], dtype=object),
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--groups", default="C,D")
    ap.add_argument("--models", default="")
    args = ap.parse_args()
    groups = {g.strip().upper() for g in args.groups.split(",") if g.strip()}
    only = {m.strip() for m in args.models.split(",") if m.strip()}
    RUNS.mkdir(parents=True, exist_ok=True)
    WF_DIR.mkdir(parents=True, exist_ok=True)
    exp = load_phase33_config()
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    overlay = load_overlay(OVERLAY_PATH)
    t_all = time.time()
    print("loading panel for alpha pipeline...", flush=True)
    panel = load_panel_for_phase35(store, progress=print)
    candidates = candidate_factors_from_screening()
    print(f"candidate factors: {len(candidates)}", flush=True)
    dataset = build_alpha_dataset(panel, candidates, horizon=5)
    RISK_CACHE.mkdir(parents=True, exist_ok=True)
    np.save(RISK_CACHE / "dataset_eligible.npy", dataset.eligible)
    print(f"dataset: {dataset.n_dates} dates x {dataset.n_syms} symbols; features={len(dataset.features)}", flush=True)
    ic_pre = precompute_weekly_ic(dataset, candidates)
    splits = make_splits(panel, mode="rolling", train_years=3.0, valid_months=6, test_months=6, horizon=5, embargo_days=5)
    sel_cache, sel_summary = build_selection_cache(
        dataset, panel, candidates, ic_pre, splits=splits,
        config=DEFAULT_SELECTION, min_factors=3, max_factors=12,
        out_path=WF_DIR / "selection_rolling.json",
    )
    cb = selection_callback(sel_cache, splits)
    ctx = BatchContext(
        store,
        start_date=dt.date(2016, 1, 1),
        end_date=dt.date(2025, 12, 31),
        warmup_calendar_days=250,
        benchmark_index="000905",
        float_shares_overlay=overlay,
    )
    cal = TradingCalendar(tuple(panel.calendar))
    rows: list[dict] = []
    # ---------------- Group C
    if "C" in groups:
        for run_id, combiner in C_MODELS:
            if only and run_id not in only and combiner not in only:
                continue
            rec_path = RUNS / f"{run_id}.json"
            score_path = SCORE_DIR / f"{run_id}.npz"
            if rec_path.exists() and score_path.exists() and not args.force:
                rec = json.loads(rec_path.read_text(encoding="utf-8"))
                rows.append(rec)
                print("reuse", run_id, flush=True)
                continue
            t0 = time.time()
            trainer = WalkForwardTrainer(
                mode="rolling",
                train_years=3.0,
                valid_months=6,
                test_months=6,
                horizon=5,
                embargo_days=5,
                purge=True,
                selection_config=DEFAULT_SELECTION,
                combiner_name=combiner,
                candidate_factors=candidates,
                min_factors=3,
                max_factors=12,
            )
            wf = trainer.run(
                dataset, panel.calendar, dt.date(2016, 1, 1), dt.date(2025, 12, 31),
                precomputed_selection=cb,
            )
            _save_scores(run_id, dataset, wf)
            write_json(WF_DIR / f"{run_id}.json", clean({
                "run_id": run_id,
                "group": "C",
                "combiner": combiner,
                "windows": wf["windows"],
                "n_splits": len(wf["splits"]),
                "mode": "rolling",
                "horizon": 5,
                "purge": True,
                "embargo_days": 5,
                "note": wf["note"],
            }))
            dates_idx = wf["date_indices"]
            if len(dates_idx) == 0:
                raise RuntimeError(f"no test scores for {run_id}")
            sp = scores_to_factor_panel(dataset, wf["scores"], dates_idx)
            first_signal = dataset.dates[int(dates_idx[0])]
            next_day = cal.next_trading_day(first_signal)
            avg_factors = float(np.mean([len(w["selected_factors"]) for w in wf["windows"]])) if wf["windows"] else 0.0
            rec = run_scores_backtest(
                ctx, exp, sp,
                run_id=run_id, group="C", label=run_id,
                first_signal_date=first_signal, next_trading_day=next_day,
                extra={
                    "model_type": "multi_factor_combiner",
                    "combiner": combiner,
                    "n_factors_avg": avg_factors,
                    "n_factors_per_window": [len(w["selected_factors"]) for w in wf["windows"]],
                    "factors_per_window": [w["selected_factors"] for w in wf["windows"]],
                    "weights_per_window": [w["weights"] for w in wf["windows"]],
                    "run_seconds": round(time.time() - t0, 2),
                },
                force=args.force,
            )
            rec["data_trust_tier"] = "exploratory_walkforward_historical_simulation"
            rows.append(rec)
            print(
                f"C {run_id}: cum={rec['metrics']['cumulative_return']} sharpe={rec['metrics']['sharpe']} "
                f"mdd={rec['metrics']['max_drawdown']} ({time.time()-t0:.1f}s)",
                flush=True,
            )
    # ---------------- Group D (ML)
    if "D" in groups:
        # risk exposures + market state features
        risk_cache = compute_risk_features(panel, dataset.dates)
        extra: dict[str, np.ndarray] = {}
        style_names = list(risk_cache["style_names"])
        for i, s in enumerate(style_names):
            extra[f"risk_{s}"] = risk_cache["style"][:, :, i].astype(np.float32)
        extra.update(market_state_features(panel, dataset.rows, dataset.n_syms))
        RISK_CACHE.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(
            RISK_CACHE / "mkt_state.npz",
            dates=np.array([str(d) for d in dataset.dates], dtype=object),
            mkt_ret_20=extra["mkt_ret_20"],
            mkt_vol_20=extra["mkt_vol_20"],
        )
        dataset_ml = build_alpha_dataset(panel, candidates, horizon=5, extra_features=extra)
        ml_extra_features = [f"risk_{s}" for s in style_names] + ["mkt_ret_20", "mkt_vol_20"]
        for run_id, alg in D_MODELS:
            if only and run_id not in only and alg not in only:
                continue
            rec_path = RUNS / f"{run_id}.json"
            score_path = SCORE_DIR / f"{run_id}.npz"
            if rec_path.exists() and score_path.exists() and not args.force:
                rec = json.loads(rec_path.read_text(encoding="utf-8"))
                rows.append(rec)
                print("reuse", run_id, flush=True)
                continue
            t0 = time.time()
            try:
                trainer = WalkForwardTrainer(
                    mode="rolling",
                    train_years=3.0,
                    valid_months=6,
                    test_months=6,
                    horizon=5,
                    embargo_days=5,
                    purge=True,
                    selection_config=DEFAULT_SELECTION,
                    ml_algorithm=alg,
                    ml_label_type="excess_return",
                    ml_extra_features=ml_extra_features,
                    candidate_factors=candidates,
                    min_factors=3,
                    max_factors=12,
                )
                wf = trainer.run(
                    dataset_ml, panel.calendar, dt.date(2016, 1, 1), dt.date(2025, 12, 31),
                    precomputed_selection=cb,
                )
                _save_scores(run_id, dataset_ml, wf)
                write_json(WF_DIR / f"{run_id}.json", clean({
                    "run_id": run_id,
                    "group": "D",
                    "algorithm": alg,
                    "label_type": "excess_return",
                    "horizon": 5,
                    "windows": wf["windows"],
                    "n_splits": len(wf["splits"]),
                    "mode": "rolling",
                    "purge": True,
                    "embargo_days": 5,
                    "extra_features": ml_extra_features,
                    "note": wf["note"],
                }))
                dates_idx = wf["date_indices"]
                if len(dates_idx) == 0:
                    raise RuntimeError(f"no test scores for {run_id}")
                sp = scores_to_factor_panel(dataset_ml, wf["scores"], dates_idx)
                first_signal = dataset_ml.dates[int(dates_idx[0])]
                next_day = cal.next_trading_day(first_signal)
                # top feature importance aggregated across windows
                imp_sum: dict[str, float] = {}
                for w in wf["windows"]:
                    for k, v in (w.get("importances") or {}).items():
                        imp_sum[k] = imp_sum.get(k, 0.0) + abs(float(v))
                imp_sorted = sorted(imp_sum.items(), key=lambda kv: -kv[1])[:25]
                rec = run_scores_backtest(
                    ctx, exp, sp,
                    run_id=run_id, group="D", label=run_id,
                    first_signal_date=first_signal, next_trading_day=next_day,
                    extra={
                        "model_type": "ml_alpha",
                        "algorithm": alg,
                        "label_type": "excess_return",
                        "horizon": 5,
                        "n_features_per_window": [len(w["parameters"].get("feature_names", [])) for w in wf["windows"]],
                        "factors_per_window": [w["selected_factors"] for w in wf["windows"]],
                        "feature_importance_aggregated": dict(imp_sorted),
                        "run_seconds": round(time.time() - t0, 2),
                    },
                    force=args.force,
                )
                rec["data_trust_tier"] = "exploratory_walkforward_historical_simulation"
                rows.append(rec)
                print(
                    f"D {run_id}: cum={rec['metrics']['cumulative_return']} sharpe={rec['metrics']['sharpe']} "
                    f"mdd={rec['metrics']['max_drawdown']} ({time.time()-t0:.1f}s)",
                    flush=True,
                )
            except Exception as exc:  # noqa: BLE001
                print(f"ERROR D {run_id}: {type(exc).__name__}: {exc}", flush=True)
                rec = {
                    "run_id": run_id,
                    "group": "D",
                    "label": run_id,
                    "algorithm": alg,
                    "error": f"{type(exc).__name__}: {exc}",
                    "data_trust_tier": "exploratory_walkforward_historical_simulation",
                }
                write_json(rec_path, clean(rec))
                rows.append(clean(rec))
    # aggregate group files
    if "C" in groups:
        c_rows = [r for r in rows if r.get("group") == "C"]
        write_json(MAT / "group_c.json", clean({"group": "C", "rows": c_rows, "n_runs": len(c_rows), "selection_summary": sel_summary}))
    if "D" in groups:
        d_rows = [r for r in rows if r.get("group") == "D"]
        write_json(MAT / "group_d.json", clean({"group": "D", "rows": d_rows, "n_runs": len(d_rows)}))
    write_json(MAT / "cd_runtime.json", {"elapsed_seconds": round(time.time() - t_all, 2), "groups": sorted(groups)})
    print(f"C/D done in {time.time()-t_all:.1f}s; rows={len(rows)}", flush=True)


if __name__ == "__main__":
    main()
