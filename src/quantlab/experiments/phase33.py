"""Phase 3.3 orchestrator — Float Market Cap Strategy Validation.

Falsification-first study of the Phase 3.2 smallest-float-market-cap strategy
(+756.57%).  Groups: exp0 exact reproduction; audit (P0 float-share audit and
PIT delay/perturbation checks); exp1 B-vs-C divergence attribution; exp2 float
ratio; exp3 IPO age; exp4 unlock/share-change events; exp5 return concentration;
exp6 yearly/extreme-market/stress; exp7 ST/delisting/risk filters; exp8 trading
costs; exp9 capital scale; exp10 rebalance frequency/positions/buffers; exp11
neutralisation; exp12 matched random controls; exp13 multi-factor preliminary;
exp14 shadow/prospective; report.

All 2016-2025 results are EXPLORATORY (already viewed; no pristine holdout).
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import yaml

from quantlab.errors import QuantlabError
from quantlab.experiments.phase32 import (
    _clean,
    _compact_record,
    _fp_meta,
    _write_json,
    _write_parquet,
    base_config,
)
from quantlab.portfolio.config import PortfolioConfig
from quantlab.storage.store import DataStore
from quantlab.timeutil import parse_date

DEFAULT_CONFIG_PATH = (
    Path(__file__).resolve().parents[3] / "configs" / "experiments" / "phase3_3.yaml"
)

GROUP_ORDER = [
    "exp0", "audit", "exp1", "exp2", "exp3", "exp4", "exp5", "exp6",
    "exp7", "exp8", "exp9", "exp10", "exp11", "exp12", "exp13", "exp14", "report",
]

C_BASE = {"strategy": "single_factor_bottom", "factor": "float_market_cap"}


def load_phase33_config(path: Path | str | None = None) -> dict[str, Any]:
    p = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not p.exists():
        raise QuantlabError(f"phase 3.3 experiment config not found: {p}")
    exp = yaml.safe_load(p.read_text(encoding="utf-8"))
    if not isinstance(exp, dict):
        raise QuantlabError("phase 3.3 experiment config must be a mapping")
    canonical = json.dumps(exp, ensure_ascii=False, sort_keys=True, default=str)
    exp["config_hash"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
    exp["config_path"] = str(p)
    return exp


def exp_out(store: DataStore, exp: dict[str, Any]) -> Path:
    out = Path(store.settings.artifacts_dir) / "experiments" / "phase3_3"
    out.mkdir(parents=True, exist_ok=True)
    exp["artifacts_dir"] = str(out)
    return out


def _base(exp: dict[str, Any], **overrides: Any) -> PortfolioConfig:
    warm = int(exp.get("base_warmup_calendar_days", 250))
    return base_config(exp, warmup=warm, **overrides)


def _c_base(exp: dict[str, Any], **overrides: Any) -> PortfolioConfig:
    kw = dict(C_BASE)
    kw.update(overrides)
    return _base(exp, **kw)


def run_full_artifact(
    store: DataStore,
    exp: dict[str, Any],
    config: PortfolioConfig,
    run_id: str,
    *,
    force: bool = False,
    window_mode: str = "trading_days",
    span: int | None = None,
    factor_override_panel: pl.DataFrame | None = None,
) -> dict[str, Any]:
    """Run (or reuse) a full engine run with saved artifacts + sidecar."""
    from quantlab.portfolio.runner import run_portfolio_from_store

    out = exp_out(store, exp)
    sidecar = out / "runs" / f"{run_id}.json"
    fp = _fp_meta()
    dv = store.compute_data_version(record=False)
    ovh = ""
    if factor_override_panel is not None:
        import hashlib as _hashlib

        _ov_sorted = factor_override_panel.select(
            pl.col("symbol").cast(pl.String), pl.col("date"), pl.col("factor_value").cast(pl.Float64)
        ).sort(["date", "symbol"])
        ovh = _hashlib.sha256(_ov_sorted.write_ipc(None).getvalue()).hexdigest()[:16]
    if sidecar.exists() and not force:
        rec = json.loads(sidecar.read_text(encoding="utf-8"))
        if (
            rec.get("config_hash") == config.config_hash()
            and rec.get("data_version") == dv
            and rec.get("implementation_fingerprint") == fp["implementation_fingerprint"]
            and rec.get("factor_window_mode") == window_mode
            and rec.get("factor_max_calendar_span") == span
            and rec.get("override_hash", "") == ovh
            and rec.get("status") == "ok"
        ):
            return rec
    res = run_portfolio_from_store(
        store,
        config,
        run_id=run_id,
        generate_report=False,
        factor_window_mode=window_mode,
        factor_max_calendar_span=span,
        factor_override_panel=factor_override_panel,
    )
    rec = _compact_record(
        run_id=run_id,
        config=config,
        metrics=res.metrics,
        benchmark_metrics=res.benchmark_metrics,
        comparison=res.comparison,
        yearly_returns=res.yearly_returns,
        info=res.info,
        data_version=res.data_version,
        input_hash=res.input_hash,
        factor_window_mode=window_mode,
        factor_max_calendar_span=span,
        artifacts_dir=str(res.artifacts_dir),
    )
    rec["override_hash"] = ovh
    _write_json(sidecar, rec)
    return rec


def _read_metrics(path: Path) -> dict[str, Any]:
    m = json.loads((path / "metrics.json").read_text(encoding="utf-8"))
    return m.get("metrics", m) if isinstance(m, dict) else {}


def _artifact_path(rec: dict[str, Any], exp: dict[str, Any]) -> Path:
    ad = rec.get("artifacts_dir")
    if ad:
        return Path(str(ad))
    return exp_out_path(exp) / "runs" / str(rec["run_id"])


def exp_out_path(exp: dict[str, Any]) -> Path:
    return Path(str(exp["artifacts_dir"]))


# ------------------------------------------------------------------ Exp 0
def run_exp0(store: DataStore, exp: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
    out = exp_out(store, exp)
    rows: dict[str, Any] = {}
    all_match = True
    ref_exact = True
    tol = float(exp.get("exp0", {}).get("tolerance", 1e-9))
    for sid, spec in sorted((exp.get("exp0", {}).get("strategies") or {}).items()):
        cfg = _base(
            exp,
            strategy=spec["strategy"],
            factor=spec["factor"],
        )
        run_id = f"p33_exp0_{sid}"
        rec = run_full_artifact(store, exp, cfg, run_id, force=force)
        m = rec["metrics"]
        ref_dir = Path(store.settings.artifacts_dir) / "backtests" / str(spec.get("reference_run_id", ""))
        ref_metrics = _read_metrics(ref_dir) if (ref_dir / "metrics.json").exists() else {}
        expected = spec.get("expected") or {}
        diffs: dict[str, Any] = {}
        for k in (
            "cumulative_return", "annualized_return", "sharpe", "max_drawdown",
            "annualized_volatility", "total_costs", "turnover_annualized",
        ):
            ref_v = ref_metrics.get(k)
            obs_v = m.get(k)
            if ref_v is not None and obs_v is not None:
                diffs[k] = float(abs(float(obs_v) - float(ref_v)))
                if diffs[k] > tol:
                    ref_exact = False
        expected_match = {}
        for k, v in expected.items():
            obs_v = m.get(k)
            ok = obs_v is not None and abs(float(obs_v) - float(v)) <= 5e-3
            expected_match[k] = bool(ok)
            if not ok:
                all_match = False
        rows[sid] = {
            "run_id": run_id,
            "strategy": spec["strategy"],
            "factor": spec["factor"],
            "config_hash": rec.get("config_hash"),
            "input_hash": rec.get("input_hash"),
            "data_version": rec.get("data_version"),
            "implementation_fingerprint": rec.get("implementation_fingerprint"),
            "metrics": {
                k: m.get(k)
                for k in (
                    "cumulative_return", "annualized_return", "annualized_volatility",
                    "sharpe", "max_drawdown", "total_costs", "turnover_annualized",
                    "avg_position_count", "avg_cash_weight", "final_nav",
                )
            },
            "reference_run_id": spec.get("reference_run_id"),
            "reference_metrics": {
                k: ref_metrics.get(k)
                for k in (
                    "cumulative_return", "annualized_return", "annualized_volatility",
                    "sharpe", "max_drawdown", "total_costs", "turnover_annualized",
                )
            },
            "abs_diff_vs_reference": diffs,
            "expected_value_match": expected_match,
            "all_expected_match": all(expected_match.values()) if expected_match else False,
            "artifacts_dir": rec.get("artifacts_dir"),
            "yearly_returns": rec.get("yearly_returns"),
        }
    payload = {
        "schema": "phase3_3_exp0_reproduction_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "tolerance": tol,
        "reference_exact_match": bool(ref_exact),
        "all_expected_match": bool(all_match),
        "strategies": rows,
        "note": (
            "Original Phase 3.2 data/config/code reproduction. If any data correction is later "
            "applied, original reproduction results are retained here and corrected reruns are "
            "reported separately; original records are never overwritten."
        ),
        **_fp_meta(),
    }
    _write_json(out / "exp0_reproduction.json", _clean(payload))
    return _clean(payload)


# ------------------------------------------------------------------ Audit / PIT
def _audit_sample_extras(store: DataStore, exp: dict[str, Any]) -> dict[str, list[str]]:
    from quantlab.experiments.float_shares_audit import _event_table, load_float_audit_frames

    artifacts = Path(store.settings.artifacts_dir)
    c_ref = (
        ((exp.get("exp0") or {}).get("strategies") or {}).get("C") or {}
    ).get("reference_run_id", "p32_exp1_C_single_factor_bottom")
    p32_art = artifacts / "backtests" / c_ref
    held: list[str] = []
    winners: list[str] = []
    losers: list[str] = []
    lowest: list[str] = []
    if (p32_art / "trades.parquet").exists():
        tr = pl.read_parquet(p32_art / "trades.parquet")
        held = sorted(set(tr["symbol"].unique().to_list()))
        sells = (
            tr.filter(pl.col("side") == "SELL")
            .group_by("symbol")
            .agg(pl.col("realized_pnl").sum().alias("pnl"))
            .sort("pnl", descending=True)
        )
        winners = sells.head(50)["symbol"].to_list()
        losers = sells.tail(50)["symbol"].to_list()
    if (p32_art / "signals.parquet").exists():
        sig = pl.read_parquet(p32_art / "signals.parquet").filter(pl.col("selected"))
        low = sig.group_by("symbol").agg(pl.col("factor_value").min().alias("min_fc")).sort("min_fc")
        lowest = low.head(50)["symbol"].to_list()
        held = sorted(set(held) | set(sig["symbol"].unique().to_list()))
    frames = load_float_audit_frames(store)
    sh_sz = set(
        frames["stock_list"].filter(pl.col("exchange").is_in(["SH", "SZ"]))["symbol"].to_list()
    )
    ev = _event_table(frames["fsd"], sh_sz).filter(pl.col("chg").abs() >= 0.2)
    by_sym = ev.group_by("symbol").agg(pl.col("chg").abs().max().alias("m")).sort("m", descending=True)
    major = by_sym.head(50)["symbol"].to_list()
    return {
        "extra_symbols": held,
        "top_winners": winners,
        "top_losers": losers,
        "lowest_float": lowest,
        "major_changes": major,
    }


def run_audit_group(store: DataStore, exp: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
    from quantlab.experiments.float_cap_research import run_perturbation_checks
    from quantlab.experiments.float_shares_audit import (
        load_float_audit_frames,
        run_float_shares_audit,
        select_validation_sample,
    )

    out = exp_out(store, exp)
    audit_dir = Path(store.settings.artifacts_dir) / "research" / "phase3_3" / "audit"
    tencent_dir = Path(store.settings.artifacts_dir) / "research" / "phase3_3" / "validation" / "tencent_bars"
    frames = load_float_audit_frames(store)
    extras = _audit_sample_extras(store, exp)
    sample = select_validation_sample(
        frames,
        random_n=int((exp.get("audit") or {}).get("random_sample_symbols", 220)),
        **extras,
    )
    _write_json(audit_dir / "validation_sample.json", sample)
    audit_payload = run_float_shares_audit(
        store,
        cfg={**exp.get("audit", {}), "config_hash": exp.get("config_hash")},
        out_dir=audit_dir,
        tencent_dir=tencent_dir if tencent_dir.exists() and any(tencent_dir.glob("symbol=*.parquet")) else None,
        sample=sample,
    )
    # PIT delay variants: C and B with float/total share availability delayed 0/1/5/20 trading days
    delay_rows: list[dict[str, Any]] = []
    base_recs: dict[str, dict[str, Any]] = {}
    for sid, spec in (("C", {"factor": "float_market_cap"}), ("B", {"factor": "market_cap"})):
        for delay in (0, 1, 5, 20):
            cfg = _base(
                exp,
                strategy="single_factor_bottom",
                factor=spec["factor"],
                float_share_delay_days=int(delay),
            )
            run_id = f"p33_pit_{sid}_delay{delay}"
            rec = run_full_artifact(store, exp, cfg, run_id, force=force)
            m = rec["metrics"]
            row = {
                "strategy": sid,
                "factor": spec["factor"],
                "delay_trading_days": int(delay),
                "run_id": run_id,
                "config_hash": rec.get("config_hash"),
                "cumulative_return": m.get("cumulative_return"),
                "annualized_return": m.get("annualized_return"),
                "sharpe": m.get("sharpe"),
                "max_drawdown": m.get("max_drawdown"),
                "turnover_annualized": m.get("turnover_annualized"),
                "total_costs": m.get("total_costs"),
            }
            if delay == 0:
                base_recs[sid] = rec
            else:
                base_dir = Path(str(base_recs[sid].get("artifacts_dir") or ""))
                cur_dir = Path(str(rec.get("artifacts_dir") or ""))
                if (base_dir / "signals.parquet").exists() and (cur_dir / "signals.parquet").exists():
                    b_sig = pl.read_parquet(base_dir / "signals.parquet").filter(pl.col("selected"))
                    c_sig = pl.read_parquet(cur_dir / "signals.parquet").filter(pl.col("selected"))
                    bd = b_sig.group_by("date").agg(pl.col("symbol").sort().alias("s"))
                    cd = c_sig.group_by("date").agg(pl.col("symbol").sort().alias("s"))
                    j = bd.join(cd, on="date", how="inner", suffix="_d")
                    if j.height:
                        same = (j["s"] == j["s_d"]).mean()
                        b_rows = b_sig.group_by("date").len().rename({"len": "n"})
                        c_rows = c_sig.group_by("date").len().rename({"len": "n"})
                        jj = b_rows.join(c_rows, on="date", how="inner", suffix="_d")
                        jac = []
                        for r in j.iter_rows(named=True):
                            sb, sc = set(r["s"]), set(r["s_d"])
                            if sb | sc:
                                jac.append(len(sb & sc) / len(sb | sc))
                        row["same_selection_share"] = float(same)
                        row["mean_jaccard"] = float(np.mean(jac)) if jac else None
                        row["n_common_dates"] = int(j.height)
                        _ = jj
            delay_rows.append(row)
    # end-to-end truncation invariance: full C vs C ending 2020-12-31
    trunc_cfg = _c_base(exp, end_date=parse_date("2020-12-31"))
    rec_trunc = run_full_artifact(store, exp, trunc_cfg, "p33_pit_C_truncated_20201231", force=force)
    c0 = base_recs.get("C") or run_full_artifact(store, exp, _c_base(exp), "p33_exp0_C", force=False)
    trunc_check: dict[str, Any] = {"status": "skipped"}
    d0 = Path(str(c0.get("artifacts_dir") or ""))
    dt_ = Path(str(rec_trunc.get("artifacts_dir") or ""))
    if (d0 / "signals.parquet").exists() and (dt_ / "signals.parquet").exists():
        cutoff = parse_date("2020-12-31")
        full_all = pl.read_parquet(d0 / "signals.parquet")
        tr_sig = pl.read_parquet(dt_ / "signals.parquet")
        full_tr = pl.read_parquet(d0 / "trades.parquet")
        tr_tr = pl.read_parquet(dt_ / "trades.parquet")
        ftr = full_tr.filter(pl.col("date") <= cutoff)
        # The last signal of the full run inside the window (cutoff date) is only
        # filled at the next open, outside the truncated window; the truncated run
        # therefore legitimately stops at the last signal date it can execute.
        last_cmp_date = tr_sig["date"].max() if tr_sig.height else cutoff
        full_sig = full_all.filter(pl.col("date") <= last_cmp_date)
        n_excluded = int(full_all.filter(
            (pl.col("date") <= cutoff) & (pl.col("date") > last_cmp_date)
        ).height)
        sig_equal = full_sig.sort(["date", "symbol"]).equals(tr_sig.sort(["date", "symbol"]))
        trade_equal = ftr.sort(["date", "symbol", "side", "shares"]).equals(
            tr_tr.sort(["date", "symbol", "side", "shares"])
        )
        trunc_check = {
            "status": "ok",
            "cutoff": "2020-12-31",
            "last_compared_signal_date": str(last_cmp_date),
            "full_run_id": c0.get("run_id"),
            "truncated_run_id": rec_trunc.get("run_id"),
            "signals_identical_before_cutoff": bool(sig_equal),
            "trades_identical_before_cutoff": bool(trade_equal),
            "n_full_signal_rows_before_cutoff": int(full_sig.height),
            "n_full_signal_rows_excluded_unfillable_at_cutoff": n_excluded,
            "n_trunc_signal_rows": int(tr_sig.height),
            "n_full_trades_before_cutoff": int(ftr.height),
            "n_trunc_trades": int(tr_tr.height),
            "note": (
                "Future bars beyond the cutoff cannot change past signals or fills if identical. "
                "Signals on the truncated window's last day are excluded because they would fill "
                "after the window ends."
            ),
        }
    perturbation = run_perturbation_checks(store, exp, out / "audit")
    payload = {
        "schema": "phase3_3_audit_group_v1",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "float_shares_audit": {
            k: audit_payload.get(k)
            for k in (
                "coverage", "delisted_coverage_gap", "integrity", "quality_labels",
                "independent_validation", "field_semantics",
            )
        },
        "pit_delay_experiments": delay_rows,
        "truncation_invariance": trunc_check,
        "future_perturbation_checks": perturbation,
        **_fp_meta(),
    }
    _write_json(out / "audit.json", _clean(payload))
    _write_parquet(out / "audit_pit_delay.parquet", delay_rows)
    return _clean(payload)


def run_experiment(
    store: DataStore,
    exp: dict[str, Any],
    *,
    groups: list[str] | None = None,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    selected = list(groups) if groups else list(GROUP_ORDER)
    unknown = [g for g in selected if g not in GROUP_ORDER]
    if unknown:
        raise QuantlabError(f"unknown Phase 3.3 experiment group(s): {unknown}")
    t0 = time.perf_counter()
    results: dict[str, Any] = {}

    def _log(msg: str) -> None:
        if progress is not None:
            progress(msg)
        print(f"[phase3_3] {msg}", flush=True)

    from quantlab.experiments import phase33_groups as G

    for g in GROUP_ORDER:
        if g not in selected:
            continue
        tg = time.perf_counter()
        _log(f"starting {g}")
        detail: dict[str, Any] = {"status": "ok"}
        if g == "exp0":
            r = run_exp0(store, exp, force=force)
            detail["all_expected_match"] = r.get("all_expected_match")
            detail["reference_exact_match"] = r.get("reference_exact_match")
        elif g == "audit":
            r = run_audit_group(store, exp, force=force)
            detail["n_delay_rows"] = len(r.get("pit_delay_experiments") or [])
        elif g == "exp1":
            r = G.run_exp1(store, exp, force=force)
            detail["summary"] = r.get("summary")
        elif g == "exp2":
            r = G.run_exp2(store, exp, force=force, progress=_log, shard=shard)
            detail["n_engine_rows"] = len(r.get("engine_rows") or [])
        elif g == "exp3":
            r = G.run_exp3(store, exp, force=force, progress=_log, shard=shard)
            detail["n_buckets"] = len(r.get("age_buckets") or [])
        elif g == "exp4":
            r = G.run_exp4(store, exp, force=force, progress=_log)
            detail["n_events"] = len(r.get("events") or [])
        elif g == "exp5":
            r = G.run_exp5(store, exp, force=force, progress=_log)
            detail["total_pnl"] = r.get("total_pnl")
        elif g == "exp6":
            r = G.run_exp6(store, exp, force=force, progress=_log)
            detail["n_years"] = len(r.get("yearly") or [])
        elif g == "exp7":
            r = G.run_exp7(store, exp, force=force, progress=_log, shard=shard)
            detail["n_controls"] = len(r.get("controls") or [])
        elif g == "exp8":
            r = G.run_exp8(store, exp, force=force, progress=_log, shard=shard)
            detail["n_rows"] = len(r.get("rows") or [])
        elif g == "exp9":
            r = G.run_exp9(store, exp, force=force, progress=_log, shard=shard)
            detail["n_rows"] = len(r.get("rows") or [])
        elif g == "exp10":
            r = G.run_exp10(store, exp, force=force, progress=_log, shard=shard)
            detail["n_rows"] = len(r.get("rows") or [])
        elif g == "exp11":
            r = G.run_exp11(store, exp, force=force, progress=_log, shard=shard)
            detail["n_ic_rows"] = len(r.get("ic") or [])
        elif g == "exp12":
            r = G.run_exp12(store, exp, force=force, progress=_log, shard=shard)
            detail["n_records"] = r.get("n_records")
        elif g == "exp13":
            r = G.run_exp13(store, exp, force=force, progress=_log, shard=shard)
            detail["n_portfolios"] = len(r.get("rows") or [])
        elif g == "exp14":
            r = G.run_exp14(store, exp, force=force, progress=_log)
            detail["n_predictions"] = r.get("n_predictions")
        elif g == "report":
            from quantlab.report.phase33_html import generate_phase33_report

            r = generate_phase33_report(store, exp)
            detail["report_path"] = r.get("report_path")
        detail["elapsed_seconds"] = round(time.perf_counter() - tg, 2)
        results[g] = detail
        _log(f"finished {g} in {detail['elapsed_seconds']}s")
    payload = {
        "experiment_id": exp.get("experiment_id"),
        "config_hash": exp.get("config_hash"),
        "groups": selected,
        "results": results,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "data_version": store.compute_data_version(record=False),
        **_fp_meta(),
    }
    _write_json(out / "run_meta.json", _clean(payload))
    return _clean(payload)


def experiment_status(store: DataStore, exp: dict[str, Any]) -> dict[str, Any]:
    out = exp_out(store, exp)
    jobs = []
    for sp in sorted((out / "jobs").glob("*/status.json")):
        try:
            st = json.loads(sp.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        jobs.append(
            {
                "job_name": st.get("job_name") or sp.parent.name,
                "status": st.get("status"),
                "total": st.get("total"),
                "completed_now": st.get("completed_now"),
                "skipped_existing": st.get("skipped_existing"),
                "failed": st.get("failed"),
                "remaining": st.get("remaining"),
                "elapsed_seconds": st.get("elapsed_seconds"),
                "eta_seconds": st.get("eta_seconds"),
                "last_run_id": st.get("last_run_id"),
                "last_status": st.get("last_status"),
                "updated_at": st.get("updated_at"),
                "implementation_fingerprint": st.get("implementation_fingerprint"),
            }
        )
    meta = json.loads((out / "run_meta.json").read_text(encoding="utf-8")) if (out / "run_meta.json").exists() else {}
    report = out / "report.html"
    return {
        "experiment_id": exp.get("experiment_id"),
        "config_hash": exp.get("config_hash"),
        "artifacts_dir": str(out),
        "data_version": store.compute_data_version(record=False),
        "jobs": jobs,
        "last_run": {
            k: meta.get(k)
            for k in ("groups", "elapsed_seconds", "data_version", "implementation_fingerprint")
        },
        "report_path": str(report) if report.exists() else None,
    }
