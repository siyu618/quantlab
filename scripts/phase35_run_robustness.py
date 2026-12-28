"""Phase 3.5 robustness grid & stress tests for candidate strategies (exploratory)."""

from __future__ import annotations

import argparse
import bisect
import datetime as dt
import json
import time

import numpy as np
import polars as pl

from quantlab.data.remediation import load_overlay
from quantlab.experiments.batch import BatchContext
from quantlab.experiments.phase33 import _base, load_phase33_config
from quantlab.experiments.phase35_alpha_pipeline import CACHE_DIR, SCORE_DIR
from quantlab.experiments.phase35_common import (
    ART,
    DATA,
    EXP_DIR,
    OVERLAY_PATH,
    clean,
    summarize_backtest,
    write_json,
)
from quantlab.storage.store import DataStore, Settings
from quantlab.universe.calendar import TradingCalendar

RB = EXP_DIR / "robustness"
RUNS = RB / "runs"
NAV = EXP_DIR / "matrix" / "nav"


def _base_scores():
    p = SCORE_DIR / "C3_family_equal_weight.npz"
    if not p.exists():
        raise RuntimeError("C3 scores missing; run scripts/phase35_run_matrix_cd.py first")
    d = np.load(p, allow_pickle=True)
    scores = d["scores"].astype(np.float64)
    dates = [dt.date.fromisoformat(str(x)) for x in d["dates"].tolist()]
    symbols = list(np.load(CACHE_DIR / "symbols.npy", allow_pickle=True).tolist())
    return scores, dates, symbols


def _calendar(store: DataStore) -> list[dt.date]:
    cal = store.read_dataset("trade_calendar")
    return sorted(d for d in cal["trade_date"].to_list() if isinstance(d, dt.date))


def _score_panel_for_config(
    store: DataStore,
    cfg,
    scores: np.ndarray,
    score_dates: list[dt.date],
    symbols: list[str],
    calendar: list[dt.date],
) -> pl.DataFrame:
    """Build PIT score override on all engine signal dates needed by cfg.

    For signal dates without an exact weekly score date, carries the latest
    earlier weekly score forward (max 10 calendar days) — PIT, documented.
    """
    tc = TradingCalendar(tuple(calendar))
    pairs = tc.rebalance_execution_dates(
        start=cfg.start_date,
        end=cfg.end_date,
        frequency=cfg.rebalance,
        every_n=cfg.rebalance_every_n,
        day_offset=cfg.rebalance_day_offset,
        anchor=cfg.rebalance_anchor,
        months=tuple(cfg.rebalance_months or ()),
    )
    signal_dates = sorted({prev for _ex, prev in pairs if prev is not None})
    ords = [d.toordinal() for d in score_dates]
    rows_date: list[dt.date] = []
    rows_sym: list[str] = []
    rows_val: list[float] = []
    for sd in signal_dates:
        pos = bisect.bisect_right(ords, sd.toordinal()) - 1
        if pos < 0:
            continue
        base_d = score_dates[pos]
        if (sd - base_d).days > 14:
            continue
        sc = scores[pos]
        cols = np.flatnonzero(np.isfinite(sc))
        rows_date.extend([sd] * len(cols))
        rows_sym.extend([symbols[int(c)] for c in cols])
        rows_val.extend(sc[cols].astype(float).tolist())
    return pl.DataFrame(
        {
            "symbol": pl.Series(rows_sym, dtype=pl.String),
            "date": pl.Series(rows_date, dtype=pl.Date),
            "factor_value": pl.Series(rows_val, dtype=pl.Float64),
        }
    ).sort(["symbol", "date"])


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    RUNS.mkdir(parents=True, exist_ok=True)
    exp = load_phase33_config()
    store = DataStore(Settings(data_dir=DATA, artifacts_dir=ART))
    overlay = load_overlay(OVERLAY_PATH)
    scores0, score_dates, symbols = _base_scores()
    cal = _calendar(store)
    tc = TradingCalendar(tuple(cal))
    first_sig = score_dates[0]
    next_day = tc.next_trading_day(first_sig)
    ctx = BatchContext(
        store,
        start_date=dt.date(2016, 1, 1),
        end_date=dt.date(2025, 12, 31),
        warmup_calendar_days=250,
        benchmark_index="000905",
        float_shares_overlay=overlay,
    )
    rows: list[dict] = []
    t_all = time.time()

    def run_variant(
        label: str,
        *,
        scores: np.ndarray | None = None,
        overrides: dict | None = None,
        extra: dict | None = None,
        base_strategy: str = "C3",
    ):
        rec_path = RUNS / f"{label}.json"
        if rec_path.exists() and not args.force:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
            print("reuse", label, flush=True)
            return rec
        ov = dict(overrides or {})
        t0 = time.time()
        try:
            if base_strategy == "C3":
                use_scores = scores0 if scores is None else scores
                cfg = _base(
                    exp,
                    strategy="single_factor_top",
                    factor="reversal_20",
                    top_n=int(ov.pop("top_n", 30)),
                    start_date=next_day,
                    end_date=dt.date(2025, 12, 31),
                    **ov,
                )
                sp = _score_panel_for_config(store, cfg, use_scores, score_dates, symbols, cal)
                res = ctx.run_backtest(
                    cfg,
                    factor_window_mode="trading_days",
                    factor_max_calendar_span=None,
                    factor_override_panel=sp,
                )
            else:  # B1 min float cap with delays
                cfg = _base(
                    exp,
                    strategy="single_factor_bottom",
                    factor="float_market_cap",
                    top_n=int(ov.pop("top_n", 30)),
                    start_date=dt.date(2016, 1, 1),
                    end_date=dt.date(2025, 12, 31),
                    **ov,
                )
                res = ctx.run_backtest(
                    cfg,
                    factor_window_mode="trading_days",
                    factor_max_calendar_span=None,
                )
            rec = summarize_backtest(
                label, "robustness", label, res, nav_dir=NAV if label == "RB_baseline_C3" else None,
                extra={"config_hash": cfg.config_hash(), "overrides": {k: (list(v) if isinstance(v, tuple) else v) for k, v in (overrides or {}).items()}, **(extra or {})},
            )
            rec["elapsed_seconds_run"] = round(time.time() - t0, 2)
            if extra and extra.get("save_forced_stress_base"):
                # capture trades/daily for stress overlay
                RB.mkdir(parents=True, exist_ok=True)
                res.daily.select(["date", "nav", "benchmark_ew_nav", "benchmark_index_nav", "drawdown"]).write_parquet(RB / "baseline_daily.parquet")
                res.trades.write_parquet(RB / "baseline_trades.parquet")
            write_json(rec_path, clean(rec))
            print(
                f"RB {label}: cum={rec['metrics']['cumulative_return']} sharpe={rec['metrics']['sharpe']} "
                f"mdd={rec['metrics']['max_drawdown']} ({time.time()-t0:.1f}s)",
                flush=True,
            )
            return rec
        except Exception as exc:  # noqa: BLE001
            rec = {"run_id": label, "group": "robustness", "label": label, "error": f"{type(exc).__name__}: {exc}"}
            write_json(rec_path, clean(rec))
            print("ERROR", label, exc, flush=True)
            return rec

    # baseline (captures trades/daily for stress)
    run_variant("RB_baseline_C3", extra={"save_forced_stress_base": True})
    # position count
    for k in (20, 30, 50, 100, 200, 300):
        rows.append(run_variant(f"RB_positions_{k}", overrides={"top_n": k}, extra={"dimension": "position_count", "value": k}))
    # rebalance frequency
    for freq in ("weekly", "biweekly", "monthly", "quarterly"):
        rows.append(run_variant(f"RB_rebalance_{freq}", overrides={"rebalance": freq}, extra={"dimension": "rebalance", "value": freq}))
    # capital stress with ADV participation cap 10%
    for cap in (100000, 300000, 500000, 1000000, 5000000, 10000000):
        rows.append(run_variant(
            f"RB_capital_{cap}",
            overrides={"initial_capital": cap, "fill_model": "adv20_amount_cap", "max_participation": 0.10},
            extra={"dimension": "capital_cny_adv10pct", "value": cap},
        ))
    # slippage sensitivity
    for bps in (5, 10, 20, 30, 50, 100):
        rows.append(run_variant(f"RB_slippage_{bps}bps", overrides={"slippage_bps": bps}, extra={"dimension": "slippage_bps", "value": bps}))
    # participation / liquidity stress
    for part in (0.005, 0.01, 0.02, 0.05, 0.10):
        rows.append(run_variant(
            f"RB_participation_{part}",
            overrides={"fill_model": "adv20_amount_cap", "max_participation": part},
            extra={"dimension": "participation", "value": part},
        ))
    # delay / doubled costs
    for sched in ("delay_1", "delay_2"):
        rows.append(run_variant(f"RB_{sched}", overrides={"execution_schedule": sched}, extra={"dimension": "execution_delay", "value": sched}))
    rows.append(run_variant("RB_doubled_costs", overrides={"cost_multiplier": 2.0}, extra={"dimension": "cost_multiplier", "value": 2.0}))
    # float share data delay on B1 (remediation sensitivity)
    for d in (1, 5, 20):
        rows.append(run_variant(
            f"RB_B1_float_delay_{d}d",
            overrides={"float_share_delay_days": d},
            base_strategy="B1",
            extra={"dimension": "float_share_delay_days", "value": d},
        ))
    # rank perturbation
    for seed in (0, 1, 2):
        s = scores0.copy()
        for j in range(s.shape[0]):
            ok = np.isfinite(s[j])
            if ok.sum() > 10:
                sd = float(np.std(s[j][ok]))
                s[j][ok] = s[j][ok] + np.random.default_rng(seed + j).normal(0.0, 0.1 * sd, size=int(ok.sum()))
        rows.append(run_variant(f"RB_rank_perturbation_{seed}", scores=s, extra={"dimension": "rank_perturbation_seed", "value": seed}))
    # factor random failure: 10% symbols missing score
    s_fail = scores0.copy()
    for j in range(s_fail.shape[0]):
        rngj = np.random.default_rng(1000 + j)
        # choose 10% of symbols that have scores
        idx = np.flatnonzero(np.isfinite(s_fail[j]))
        if len(idx) > 10:
            drop = rngj.choice(idx, size=max(1, len(idx) // 10), replace=False)
            s_fail[j, drop] = np.nan
    rows.append(run_variant("RB_factor_random_failure_10pct", scores=s_fail, extra={"dimension": "factor_data_failure", "value": 0.10}))
    # universe missing data: exclude 10% symbols
    rng_u = np.random.default_rng(7)
    excl = set(rng_u.choice(symbols, size=max(1, len(symbols) // 10), replace=False).tolist())
    keep = tuple(sorted(s for s in symbols if s not in excl))
    rows.append(run_variant(
        "RB_universe_missing_10pct",
        overrides={"universe_symbols": keep},
        extra={"dimension": "universe_missing_fraction", "value": 0.10},
    ))
    write_json(RB / "robustness.json", clean({
        "schema": "phase3_5_robustness_v1",
        "research_stage": "exploratory",
        "design": "stratified: full matrix baseline -> representative C3 robustness -> cost/liquidity/risk stress; no test-set cherry-picking",
        "rows": rows,
        "n_runs": len(rows),
        "elapsed_seconds": round(time.time() - t_all, 2),
        "notes": [
            "All variants keep 2016-2025 exploratory history and document differences; no winning variant is promoted.",
            "Monthly/quarterly score signals carry the latest weekly score forward (PIT, <=14 calendar days) because the alpha panel was produced weekly.",
            "Capital/participation stresses use fill_model=adv20_amount_cap as an execution model, not observed capacity.",
        ],
    }))
    scalar_rows = []
    for r in rows:
        rec = {
            "run_id": r.get("run_id"),
            "group": r.get("group"),
            "label": r.get("label"),
            "dimension": r.get("dimension"),
            "value": str(r.get("value")) if r.get("value") is not None else None,
            "error": r.get("error"),
        }
        for k, v in (r.get("metrics") or {}).items():
            rec["m_" + k] = v
        scalar_rows.append(rec)
    if scalar_rows:
        pl.DataFrame(scalar_rows, infer_schema_length=None).write_parquet(RB / "robustness.parquet")
    print("robustness done", len(rows), flush=True)

    # ---------------- stress overlay (post-hoc on baseline, not selection)
    stress: dict = {"schema": "phase3_5_stress_v1", "research_stage": "exploratory"}
    base_path = RUNS / "RB_baseline_C3.json"
    if base_path.exists():
        base = json.loads(base_path.read_text(encoding="utf-8"))
        daily_p = RB / "baseline_daily.parquet"
        trades_p = RB / "baseline_trades.parquet"
        if daily_p.exists() and trades_p.exists():
            daily = pl.read_parquet(daily_p)
            trades = pl.read_parquet(trades_p)
            # historical extreme windows
            windows = {
                "2016-01_selloff": ("2016-01-01", "2016-01-31"),
                "2018-10_selloff": ("2018-10-01", "2018-10-31"),
                "2020-02_03_covid": ("2020-02-01", "2020-03-31"),
                "2024-01_02_microcap_crash": ("2024-01-01", "2024-02-29"),
                "2024-09_rally": ("2024-09-01", "2024-10-31"),
                "2025-04_tariff": ("2025-04-01", "2025-04-30"),
            }
            extreme = {}
            for wname, (a, b) in windows.items():
                sub = daily.filter(pl.col("date").is_between(dt.date.fromisoformat(a), dt.date.fromisoformat(b)))
                if sub.height < 2:
                    extreme[wname] = {"start": a, "end": b, "note": "no data in test window"}
                    continue
                n0 = float(sub["nav"][0])
                n1 = float(sub["nav"][-1])
                ew0 = float(sub["benchmark_ew_nav"][0])
                ew1 = float(sub["benchmark_ew_nav"][-1])
                peak = np.maximum.accumulate(sub["nav"].to_numpy().astype(float))
                mdd = float(np.min(sub["nav"].to_numpy().astype(float) / peak - 1.0))
                extreme[wname] = {
                    "start": a,
                    "end": b,
                    "strategy_return": n1 / n0 - 1.0 if n0 > 0 else None,
                    "ew_benchmark_return": ew1 / ew0 - 1.0 if ew0 > 0 else None,
                    "max_drawdown_in_window": mdd,
                }
            stress["extreme_windows"] = extreme
            # sell-delay / forced no-sell diagnostic: trade-level price impact
            # only (delayed exit price vs actual exec price), with an explicit
            # coherent construction that does NOT add overlapping NAV deltas
            # (the legacy _forced_no_sell_stress overlay double-counted
            # reinvested proceeds; excluded here).
            try:
                syms = sorted(set(trades["symbol"].to_list()))
                d0 = daily["date"].min() - dt.timedelta(days=10)
                d1 = daily["date"].max()
                bars = ctx.inputs.bars.filter(
                    pl.col("symbol").is_in(syms)
                    & pl.col("date").is_between(d0, d1)
                ).select(["symbol", "date", "open", "close"])
                dates = sorted(daily["date"].to_list())
                date_idx = {d: i for i, d in enumerate(dates)}
                open_map: dict[str, dict[dt.date, float]] = {}
                close_map: dict[str, dict[dt.date, float]] = {}
                for r in bars.to_dicts():
                    if r["open"] is not None and r["open"] > 0:
                        open_map.setdefault(str(r["symbol"]), {})[r["date"]] = float(r["open"])
                    if r["close"] is not None and r["close"] > 0:
                        close_map.setdefault(str(r["symbol"]), {})[r["date"]] = float(r["close"])
                sells = trades.filter(pl.col("side") == "SELL")
                sell_list = sells.to_dicts()
                sell_impact = []
                for delay in (3, 5, 10):
                    pnl_diffs = []
                    notionals = []
                    n_priced = 0
                    for r in sell_list:
                        sym = str(r["symbol"])
                        d = r["date"]
                        i0 = date_idx.get(d)
                        if i0 is None:
                            continue
                        sh = float(r.get("shares") or 0)
                        entry = float(r.get("exec_price") or 0)
                        if sh <= 0 or entry <= 0:
                            continue
                        target_i = min(len(dates) - 1, i0 + int(delay))
                        exit_price = None
                        for j in range(target_i, min(len(dates), target_i + 11)):
                            p = open_map.get(sym, {}).get(dates[j])
                            if p is not None and p > 0:
                                exit_price = p
                                break
                        if exit_price is None:
                            for j in range(min(len(dates) - 1, target_i + 10), i0 - 1, -1):
                                p = close_map.get(sym, {}).get(dates[j])
                                if p is not None and p > 0:
                                    exit_price = p
                                    break
                        if exit_price is None:
                            continue
                        n_priced += 1
                        diff = sh * (exit_price - entry)
                        pnl_diffs.append(diff)
                        notionals.append(sh * entry)
                    tot_pnl = float(np.sum(pnl_diffs)) if pnl_diffs else 0.0
                    tot_not = float(np.sum(notionals)) if notionals else 0.0
                    arr = np.asarray(pnl_diffs, dtype=np.float64)
                    sell_impact.append(
                        {
                            "sell_delay_days": int(delay),
                            "n_blocked_sells": len(sell_list),
                            "n_sells_priced": int(n_priced),
                            "pct_sells_blocked": 1.0 if len(sell_list) else 0.0,
                            "sum_pnl_difference_cny": tot_pnl,
                            "weighted_avg_price_impact": (tot_pnl / tot_not) if tot_not > 0 else None,
                            "mean_price_impact": float(arr.mean()) if len(arr) else None,
                            "median_price_impact": float(np.median(arr)) if len(arr) else None,
                            "pct_negative_impact": float((arr < 0).mean()) if len(arr) else None,
                            "caveat": (
                                "Trade-level diagnostic only: compares delayed exit price vs actual exec price for each SELL; "
                                "does NOT construct a revised NAV (no reinvestment/proceeds overlap assumed) and is not an engine backtest."
                            ),
                        }
                    )
                stress["sell_delay_impact"] = sell_impact
                stress["sell_delay_note"] = (
                    "Replaces the legacy forced-no-sell NAV overlay whose Markov deltas double-counted reinvested proceeds; "
                    "this is a transparent per-sell delayed-exit price impact diagnostic."
                )
            except Exception as exc:  # noqa: BLE001
                stress["sell_delay_impact"] = {"error": f"{type(exc).__name__}: {exc}"}
            # limit-down shock scenario (model, not backtest)
            nav = daily["nav"].to_numpy().astype(float)
            ew = daily["benchmark_ew_nav"].to_numpy().astype(float)
            rs = np.diff(nav) / np.where(nav[:-1] > 0, nav[:-1], np.nan)
            rb = np.diff(ew) / np.where(ew[:-1] > 0, ew[:-1], np.nan)
            ok = np.isfinite(rs) & np.isfinite(rb)
            beta = float(np.cov(rs[ok], rb[ok])[0, 1] / np.var(rb[ok], ddof=1)) if ok.sum() > 5 else None
            shock = 0.9**3 - 1.0
            stress["consecutive_limit_down_scenario"] = {
                "description": "Model scenario: equity market falls -10% on 3 consecutive days; no forced liquidation modelled; beta-scaled first-order shock.",
                "market_shock_3d": shock,
                "strategy_beta_to_ew": beta,
                "estimated_nav_shock": (beta * shock) if beta is not None and shock is not None else None,
                "note": "This is a first-order beta scenario, NOT an engine backtest; forced-no-sell overlay is the trade-replay stress.",
            }
        stress["baseline_metrics"] = base.get("metrics")
    write_json(RB / "stress.json", clean(stress))
    print("stress done", flush=True)


if __name__ == "__main__":
    main()
