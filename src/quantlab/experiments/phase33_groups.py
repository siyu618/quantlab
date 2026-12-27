"""Phase 3.3 experiment group implementations (exp1..exp14).

Every experiment reuses the frozen Phase 3.2 engine/accounting/execution rules,
the fingerprint-aware BatchJobRunner and the dense PIT research panel.  All
results are exploratory (2016-2025 already viewed).
"""

from __future__ import annotations

import bisect
import datetime as dt
import json
import math
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.errors import QuantlabError
from quantlab.experiments.batch import BatchTask
from quantlab.experiments.float_cap_research import (
    _factor,
    _symbol_col_map,
    analyze_bc_divergence,
    compute_group_returns,
    compute_ic_summary,
    execution_aware_forward_returns,
    load_panel,
    weekly_rebalance_pairs,
)
from quantlab.experiments.low_liquidity_research import (
    _clean,
    _ols_fit,
    _p_from_t,
    _rank01,
    _write_json,
    _write_parquet,
    newey_west_tstat,
    run_exp2_theoretical,
)
from quantlab.experiments.phase32 import _fp_meta, _task, run_batch_group
from quantlab.experiments.phase33 import (
    _base,
    _c_base,
    exp_out,
    run_full_artifact,
)
from quantlab.storage.store import DataStore
from quantlab.timeutil import parse_date


def _fp() -> str:
    return str(_fp_meta()["implementation_fingerprint"])


def _run_tasks(
    store: DataStore,
    exp: dict[str, Any],
    group: str,
    tasks: list[BatchTask],
    *,
    force: bool = False,
    shard: tuple[int, int] | None = None,
    spec_extra: str = "",
    job_prefix: str | None = None,
    progress_every: int = 5,
) -> tuple[list[dict[str, Any]], str]:
    prefix = job_prefix or group
    if shard is not None:
        k, n = shard
        tasks = [t for idx, t in enumerate(tasks) if idx % n == k]
        job_name = f"{prefix}_s{k}of{n}"
    else:
        job_name = prefix
        if not force:
            by_id = {t.run_id: t for t in tasks}
            expected_ids = set(by_id)
            existing = {r["run_id"]: r for r in _collect_records(store, exp, prefix)}
            def _matches(t: BatchTask, rec: dict[str, Any]) -> bool:
                return (
                    rec.get("config_hash") == t.config_hash
                    and rec.get("factor_window_mode") == t.factor_window_mode
                    and rec.get("factor_max_calendar_span") == t.factor_max_calendar_span
                    and rec.get("override_id", "") == t.override_id
                    and rec.get("override_hash", "") == t.override_hash
                )
            stale = sorted(i for i in expected_ids if i in existing and not _matches(by_id[i], existing[i]))
            if stale:
                # Config/override changed for identical run_ids: do not reuse
                # stale records silently; the batch runner will recompute them.
                existing = {k: v for k, v in existing.items() if k not in set(stale)}
            if expected_ids and expected_ids <= set(existing):
                return [existing[i] for i in sorted(expected_ids)], job_name
            out = exp_out(store, exp)
            shard_dirs = sorted((out / "jobs").glob(f"{prefix}_s*of*"))
            if shard_dirs and expected_ids - set(existing):
                missing = sorted(expected_ids - set(existing))
                raise QuantlabError(
                    f"group {group}: {len(missing)} task(s) missing from shard results "
                    f"(e.g. {missing[:3]}); finish all shards before summarizing"
                )
    recs = run_batch_group(
        store,
        exp,
        group,
        tasks,
        force=force,
        spec_extra=spec_extra or group,
        job_name=job_name,
        progress_every=progress_every,
    )
    return recs, job_name


def _collect_records(
    store: DataStore, exp: dict[str, Any], job_prefix: str
) -> list[dict[str, Any]]:
    """Read latest ok records for current fingerprint/data version from job dirs."""
    out = exp_out(store, exp)
    dv = store.compute_data_version(record=False)
    fp = _fp()
    merged: dict[str, dict[str, Any]] = {}
    for job_dir in sorted((out / "jobs").glob(f"{job_prefix}*")):
        rp = job_dir / "results.jsonl"
        if not rp.exists():
            continue
        for line in rp.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except Exception:  # noqa: BLE001
                continue
            if rec.get("status") == "ok" and rec.get("implementation_fingerprint") == fp and rec.get("data_version") == dv:
                merged[str(rec["run_id"])] = rec
    return [merged[k] for k in sorted(merged)]


def _row_from_record(
    rec: dict[str, Any], extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    m = rec.get("metrics") or {}
    row = {
        "run_id": rec.get("run_id"),
        "config_hash": rec.get("config_hash"),
        "cumulative_return": m.get("cumulative_return"),
        "annualized_return": m.get("annualized_return"),
        "annualized_volatility": m.get("annualized_volatility"),
        "sharpe": m.get("sharpe"),
        "max_drawdown": m.get("max_drawdown"),
        "turnover_annualized": m.get("turnover_annualized"),
        "total_costs": m.get("total_costs"),
        "avg_position_count": m.get("avg_position_count"),
        "avg_cash_weight": m.get("avg_cash_weight"),
        "final_nav": m.get("final_nav"),
        "yearly_returns": (rec.get("yearly_returns") or {}).get("strategy"),
    }
    if extra:
        row.update(extra)
    return row


def _artifact_dir(rec: dict[str, Any]) -> Path:
    ad = rec.get("artifacts_dir")
    if ad:
        return Path(str(ad))
    raise QuantlabError(f"record {rec.get('run_id')} has no artifacts_dir (batch record)")


# ================================================================== Exp 1
def _symbol_pnl_table(art_dir: Path) -> pl.DataFrame:
    """Per-symbol total P&L (realised + delisting settlement + dividends + terminal unrealized)."""
    trades = pl.read_parquet(art_dir / "trades.parquet")
    positions = pl.read_parquet(art_dir / "positions.parquet")
    ca = pl.read_parquet(art_dir / "corporate_actions.parquet")
    sells = trades.filter(pl.col("side") == "SELL")
    realized = (
        sells.group_by("symbol").agg(pl.col("realized_pnl").sum().alias("realized"))
        if sells.height
        else pl.DataFrame(schema={"symbol": pl.String, "realized": pl.Float64})
    )
    delist = ca.filter(
        (pl.col("portfolio") == "strategy") & (pl.col("event_type") == "delisted_settlement")
    )
    drows = []
    for r in delist.to_dicts():
        sub = positions.filter((pl.col("symbol") == r["symbol"]) & (pl.col("date") <= r["date"])).sort("date")
        cb = float(sub["cost_basis"][-1]) if sub.height else 0.0
        drows.append({"symbol": r["symbol"], "delist_pnl": float(r["net_cash"]) - cb})
    dd = (
        pl.DataFrame(drows).group_by("symbol").agg(pl.col("delist_pnl").sum())
        if drows
        else pl.DataFrame(schema={"symbol": pl.String, "delist_pnl": pl.Float64})
    )
    div = (
        ca.filter(
            (pl.col("portfolio") == "strategy")
            & pl.col("event_type").is_in(["dividend", "dividend_and_bonus"])
        )
        .group_by("symbol")
        .agg(pl.col("net_cash").sum().alias("dividends"))
        if ca.height
        else pl.DataFrame(schema={"symbol": pl.String, "dividends": pl.Float64})
    )
    last_date = positions["date"].max()
    unreal = positions.filter(pl.col("date") == last_date).select(
        ["symbol", pl.col("unrealized_pnl").cast(pl.Float64).alias("unrealized_final")]
    )
    syms = sorted(set(positions["symbol"].to_list()) | set(trades["symbol"].to_list()))
    df = pl.DataFrame({"symbol": syms})
    for part in (realized, dd, div, unreal):
        if part.height:
            df = df.join(part, on="symbol", how="left")
    for c in ("realized", "delist_pnl", "dividends", "unrealized_final"):
        if c not in df.columns:
            df = df.with_columns(pl.lit(0.0, dtype=pl.Float64).alias(c))
        df = df.with_columns(pl.col(c).fill_null(0.0))
    return df.with_columns(
        (pl.col("realized") + pl.col("delist_pnl") + pl.col("dividends") + pl.col("unrealized_final")).alias("total_pnl")
    )


def _exp1_delisted_gap(
    store: DataStore,
    exp: dict[str, Any],
    out: Path,
    exp0: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
) -> dict[str, Any]:
    """Exp1 add-on: quantify the delisted-symbol coverage gap between B/A and C.

    C (float_market_cap) can never select any delisted symbol because float shares
    are missing for all of them; B (market_cap) and A (amount) can.  This block
    measures (a) per-strategy delisted holdings and P&L, (b) B/A/C on the common
    float-covered universe, and (c) a rigorous lower bound on how many delisted
    names should have ranked inside C's top 30 if their float shares existed.
    """
    dl = store.read_dataset("delistings")
    if "exchange" in dl.columns:
        dl_shsz = dl.filter(pl.col("exchange").is_in(["SH", "SZ"]))
    else:
        dl_shsz = dl.filter(
            pl.col("symbol").str.starts_with("60")
            | pl.col("symbol").str.starts_with("68")
            | pl.col("symbol").str.starts_with("00")
            | pl.col("symbol").str.starts_with("30")
        )
    if "delist_date" in dl_shsz.columns:
        dl_shsz = dl_shsz.filter(pl.col("delist_date") >= dt.date(2016, 1, 1))
    delisted = set(dl_shsz["symbol"].to_list())

    # Delisted holdings & P&L split for A/B/C
    art = {sid: Path(str(exp0["strategies"][sid]["artifacts_dir"])) for sid in ("A", "B", "C")}
    pnl_split: dict[str, Any] = {}
    for sid in ("A", "B", "C"):
        df = _symbol_pnl_table(art[sid]).with_columns(pl.col("symbol").is_in(list(delisted)).alias("is_delisted"))
        g = df.group_by("is_delisted").agg(
            pl.len().alias("n_symbols"),
            pl.col("total_pnl").sum().alias("total_pnl"),
            pl.col("delist_pnl").sum().alias("delist_pnl"),
        )
        rows = {str(bool(r["is_delisted"])): r for r in g.to_dicts()}
        sig = pl.read_parquet(art[sid] / "signals.parquet").filter(pl.col("selected"))
        sig_del = sig.filter(pl.col("symbol").is_in(list(delisted)))
        pnl_split[sid] = {
            "total_pnl": float(df["total_pnl"].sum()),
            "n_distinct_symbols": int(df.height),
            "delisted_held_symbols": int(rows.get("True", {}).get("n_symbols", 0)),
            "non_delisted_held_symbols": int(rows.get("False", {}).get("n_symbols", 0)),
            "delisted_total_pnl": float(rows.get("True", {}).get("total_pnl", 0.0)),
            "non_delisted_total_pnl": float(rows.get("False", {}).get("total_pnl", 0.0)),
            "delisted_delist_settlement_pnl": float(rows.get("True", {}).get("delist_pnl", 0.0)),
            "selected_rows_delisted": int(sig_del.height),
            "selected_rows_total": int(sig.height),
            "selected_delisted_symbols": int(sig_del["symbol"].n_unique()) if sig_del.height else 0,
            "selected_delisted_share": float(sig_del.height / max(sig.height, 1)),
        }

    # Common float-covered universe: symbols with a daily float series or positive cninfo float shares
    fsd_syms = set(store.read_dataset("float_shares_daily")["symbol"].unique().to_list())
    sc = store.read_dataset("share_capital")
    cn_float_syms = (
        set(sc.filter(pl.col("float_shares") > 0)["symbol"].unique().to_list())
        if sc.height and "float_shares" in sc.columns
        else set()
    )
    _sl_df = store.read_dataset("stock_list")
    if "exchange" in _sl_df.columns:
        sl_syms = set(_sl_df.filter(pl.col("exchange").is_in(["SH", "SZ"]))["symbol"].to_list())
    else:
        sl_syms = set(_sl_df["symbol"].to_list())
    all_sl = sl_syms | delisted
    common_syms = tuple(sorted(s for s in (fsd_syms | cn_float_syms) if s in all_sl and s not in delisted))
    common_set = set(common_syms)
    missing_from_common_delisted = len(delisted - common_set)

    runs: dict[str, Any] = {}
    for sid, kw in (
        ("A", {"strategy": "low_liquidity", "factor": "amount_mean_20"}),
        ("B", {"strategy": "single_factor_bottom", "factor": "market_cap"}),
        ("C", {"strategy": "single_factor_bottom", "factor": "float_market_cap"}),
    ):
        cfg = _base(exp, universe_symbols=common_syms, **kw)
        rec = run_full_artifact(store, exp, cfg, f"p33_exp1_{sid}_common_universe", force=force)
        m = rec["metrics"]
        runs[sid] = {
            "run_id": rec.get("run_id"),
            "config_hash": rec.get("config_hash"),
            "universe_size": int(len(common_syms)),
            "cumulative_return": m.get("cumulative_return"),
            "annualized_return": m.get("annualized_return"),
            "sharpe": m.get("sharpe"),
            "max_drawdown": m.get("max_drawdown"),
            "turnover_annualized": m.get("turnover_annualized"),
            "total_costs": m.get("total_costs"),
            "metrics": m,
        }

    # Lower-bound contamination of C's top-30 by delisted names:
    # float_cap <= total_cap always, so if a delisted name's total_cap <= C's
    # 30th-smallest selected float_cap it necessarily ranks at/below the cutoff.
    panel = load_panel(store, exp, progress=progress)
    f_mcap = _factor(panel, "market_cap")
    f_fcap = _factor(panel, "float_market_cap")
    elig = panel.eligibility(st_source="legacy")
    del_ever = panel.delist_date_ord < 10**9
    c_sig = pl.read_parquet(art["C"] / "signals.parquet").filter(pl.col("selected"))
    lb_rows: list[dict[str, Any]] = []
    for d, grp in c_sig.group_by("date"):
        dd = d[0] if isinstance(d, tuple) else d
        if not isinstance(dd, dt.date):
            dd = parse_date(str(dd))
        di = panel.date_row(dd)
        if di is None:
            continue
        cutoff = float(grp["factor_value"].max())
        n30 = int(grp.height)
        cand = elig[di] & del_ever & np.isfinite(f_mcap[di]) & ~np.isfinite(f_fcap[di])
        mc = f_mcap[di, cand]
        n_lb = int(np.sum(mc <= cutoff)) if len(mc) else 0
        n_proxy = int(np.sum(0.30 * mc <= cutoff)) if len(mc) else 0
        lbs = [panel.symbols[int(c)] for c in np.flatnonzero(cand)[mc <= cutoff]] if len(mc) else []
        lb_rows.append(
            {
                "date": str(dd),
                "c_cutoff_float_cap": cutoff,
                "n_selected": n30,
                "n_delisted_invisible_with_total_cap": int(len(mc)),
                "n_lower_bound_total_cap_le_cutoff": n_lb,
                "n_proxy_ratio030_le_cutoff": n_proxy,
                "lower_bound_symbols": lbs,
            }
        )
    lb_df = pl.DataFrame(lb_rows) if lb_rows else pl.DataFrame()
    lb_summary = {
        "n_rebalance_dates": int(lb_df.height),
        "mean_delisted_invisible_with_total_cap": float(lb_df["n_delisted_invisible_with_total_cap"].mean()) if lb_df.height else None,
        "mean_lower_bound_names_per_rebalance": float(lb_df["n_lower_bound_total_cap_le_cutoff"].mean()) if lb_df.height else None,
        "max_lower_bound_names_per_rebalance": int(lb_df["n_lower_bound_total_cap_le_cutoff"].max()) if lb_df.height else None,
        "dates_with_at_least_one_lower_bound_name": int((lb_df["n_lower_bound_total_cap_le_cutoff"] > 0).sum()) if lb_df.height else 0,
        "total_lower_bound_name_slots": int(lb_df["n_lower_bound_total_cap_le_cutoff"].sum()) if lb_df.height else 0,
        "mean_proxy_ratio030_names_per_rebalance": float(lb_df["n_proxy_ratio030_le_cutoff"].mean()) if lb_df.height else None,
        "note": (
            "Lower bound: a delisted symbol with PIT total_cap <= C's 30th-smallest selected float_cap must also "
            "have float_cap <= that cutoff (since float_shares <= total_shares), so it would occupy a top-30 slot "
            "or displace another name if its float shares were known. Eligibility uses the same legacy PIT rules; "
            "names whose only missing input is float shares are counted. The 30% ratio column is an illustrative "
            "proxy assumption, NOT a data-based estimate."
        ),
    }
    payload = {
        "schema": "phase3_3_exp1_delisted_gap_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "delisted_2016plus_symbols": int(len(delisted)),
        "delisted_missing_from_common_universe": int(missing_from_common_delisted),
        "common_universe_size": int(len(common_syms)),
        "pnl_split": pnl_split,
        "common_universe_runs": runs,
        "c_lower_bound_contamination": lb_summary,
        "notes": [
            "All numbers are exploratory diagnostics on 2016-2025.",
            "C's universe silently excludes every delisted symbol because float shares are missing; B and A can hold them.",
            "Common-universe runs restrict A/B/C to the same float-covered symbol set to remove the universe asymmetry.",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp1_delisted_gap.json", _clean(payload))
    if lb_df.height:
        _write_parquet(
            out / "exp1_delisted_lower_bound.parquet",
            lb_df.select([c for c in lb_df.columns if c != "lower_bound_symbols"]),
        )
    return _clean(payload)


def run_exp1(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    exp0_path = out / "exp0_reproduction.json"
    if not exp0_path.exists() or force:
        from quantlab.experiments.phase33 import run_exp0

        run_exp0(store, exp, force=False)
    exp0 = json.loads(exp0_path.read_text(encoding="utf-8"))
    res = analyze_bc_divergence(store, exp, exp0, out)
    gap = _exp1_delisted_gap(store, exp, out, exp0, force=force, progress=progress)
    # merge the delisted-gap summary into exp1_divergence.json so report/summary reader sees it
    dive_path = out / "exp1_divergence.json"
    if dive_path.exists():
        dive = json.loads(dive_path.read_text(encoding="utf-8"))
        dive["delisted_gap"] = {
            "delisted_2016plus_symbols": gap.get("delisted_2016plus_symbols"),
            "pnl_split": gap.get("pnl_split"),
            "common_universe_runs": {
                sid: {
                    k: v for k, v in rec.items() if k not in ("metrics",)
                }
                for sid, rec in (gap.get("common_universe_runs") or {}).items()
            },
            "c_lower_bound_contamination": gap.get("c_lower_bound_contamination"),
        }
        _write_json(dive_path, dive)
    res = dict(res)
    res["delisted_gap"] = {
        "pnl_split": gap.get("pnl_split"),
        "c_lower_bound_contamination": gap.get("c_lower_bound_contamination"),
        "common_universe_runs": {
            sid: {k: v for k, v in rec.items() if k != "metrics"}
            for sid, rec in (gap.get("common_universe_runs") or {}).items()
        },
    }
    return _clean(res)


# ================================================================== Exp 2
def run_exp2(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e2 = exp.get("exp2") or {}
    strategies = e2.get("strategies") or {}
    tasks: list[BatchTask] = []
    spec_extra = []
    for sid, spec in sorted(strategies.items()):
        ov = {
            "strategy": spec["strategy"],
            "factor": spec["factor"],
            "top_n": int(spec.get("top_n", 0)),
        }
        if spec.get("top_percentile"):
            ov["top_percentile"] = float(spec["top_percentile"])
        cfg = _base(exp, **ov)
        tasks.append(_task(f"p33_exp2_{sid}", cfg, tags={"sid": sid, "factor": spec["factor"]}))
        spec_extra.append(f"{sid}:{cfg.config_hash()[:8]}")
    _, job_name = _run_tasks(
        store, exp, "exp2_engine", tasks, force=force, shard=shard,
        spec_extra="|".join(spec_extra), job_prefix="exp2_engine",
    )
    rows: list[dict[str, Any]] = []
    if shard is None:
        recs = _collect_records(store, exp, "exp2_engine")
        by_id = {r["run_id"]: r for r in recs}
        for sid, spec in sorted(strategies.items()):
            rec = by_id.get(f"p33_exp2_{sid}")
            if rec:
                rows.append(
                    _row_from_record(
                        rec,
                        {"sid": sid, "factor": spec["factor"], "strategy": spec["strategy"]},
                    )
                )
        # ---- research layer
        panel = load_panel(store, exp, progress=progress)
        ic_rows: list[dict[str, Any]] = []
        coverage_rows: list[dict[str, Any]] = []
        for fac in ("float_ratio", "restricted_ratio", "float_market_cap", "log_float_market_cap", "market_cap"):
            fp = _factor(panel, fac)
            for h in e2.get("ic_horizons") or [5, 20]:
                r = compute_ic_summary(panel, fp, horizon=int(h))
                r.pop("series", None)
                r["factor"] = fac
                ic_rows.append(r)
            # PIT coverage on weekly signal dates
            sig_rows = [panel.date_row(sd) for _, sd in weekly_rebalance_pairs(panel, panel.start_date, panel.end_date)]
            sig_rows = [r for r in sig_rows if r is not None]
            elig = panel.eligibility(st_source="legacy")
            cov = []
            for r in sig_rows:
                e = int(elig[r].sum())
                f = int((elig[r] & np.isfinite(fp[r])).sum())
                cov.append(f / e if e else np.nan)
            cov = np.asarray(cov, dtype=np.float64)
            coverage_rows.append(
                {
                    "factor": fac,
                    "n_signal_dates": int(len(cov)),
                    "mean_eligible_coverage": float(np.nanmean(cov)) if len(cov) else None,
                    "min_coverage": float(np.nanmin(cov)) if len(cov) else None,
                    "median_coverage": float(np.nanmedian(cov)) if len(cov) else None,
                }
            )
        # decile forward returns for ratio factors
        group_rows: dict[str, Any] = {}
        for fac in ("float_ratio", "restricted_ratio", "float_market_cap"):
            fp = _factor(panel, fac)
            g = compute_group_returns(panel, fp, horizon=5, n_groups=10)
            g.pop("series", None)
            group_rows[fac] = g
        # double sorts (theoretical, 5x5 and 10x10)
        ds_dir = out / "exp2"
        ds_res = run_exp2_theoretical(
            panel,
            sort_pairs=list(e2.get("double_sorts") or []),
            buckets=[int(b) for b in (e2.get("buckets") or [5, 10])],
            out_dir=ds_dir,
        )
        summary = {
            "schema": "phase3_3_exp2_float_ratio_v1",
            "research_stage": "exploratory",
            "data_version": store.compute_data_version(record=False),
            "config_hash": exp.get("config_hash"),
            "engine_rows": rows,
            "ic": ic_rows,
            "coverage": coverage_rows,
            "group_returns": group_rows,
            "double_sort": {
                "n_rebalance_periods": (ds_res.get("summary") or {}).get("n_rebalance_periods"),
                "n_groups": len(ds_res.get("groups") or []),
            },
            "notes": [
                "float_ratio = float_shares / total_shares (share-structure proxy, NOT free-float ratio).",
                "restricted_ratio = 1 - float_ratio (proxy only; historical lock-up counts are not directly used).",
                "log(float_market_cap) = log(market_cap) + log(float_ratio) exactly; do not put all three collinear regressors in one regression and interpret coefficients.",
                "Double-sort returns are theoretical gross adjusted open-to-open weekly returns on the same PIT eligible universe; engine columns include costs/lots/limits.",
            ],
            **_fp_meta(),
        }
        _write_json(out / "exp2_float_ratio.json", _clean(summary))
        _write_parquet(out / "exp2_engine.parquet", rows)
        _write_parquet(out / "exp2_ic.parquet", ic_rows)
        _write_parquet(out / "exp2_coverage.parquet", coverage_rows)
        return _clean(summary)
    return {"engine_rows": rows}


# ================================================================== Exp 3
def run_exp3(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e3 = exp.get("exp3") or {}
    tasks: list[BatchTask] = []
    desc: dict[str, Any] = {}
    # min listing day filters
    for d in e3.get("min_listing_days") or [60, 120, 250, 500, 750, 1000, 1250, 2500]:
        for tag, kw in (("C", {"strategy": "single_factor_bottom", "factor": "float_market_cap"}),):
            if tag == "C" or int(d) in (500, 750):
                cfg = _base(exp, min_listing_days=int(d), **kw)
                rid = f"p33_exp3_minlist_{tag}_{d}"
                tasks.append(_task(rid, cfg, tags={"kind": "min_listing", "strategy": tag, "min_listing_days": int(d)}))
                desc[rid] = {"kind": "min_listing", "strategy": tag, "min_listing_days": int(d)}
    for d in (500, 750):
        for tag, kw in (("A", {"strategy": "low_liquidity", "factor": "amount_mean_20"}), ("B", {"strategy": "single_factor_bottom", "factor": "market_cap"})):
            cfg = _base(exp, min_listing_days=int(d), **kw)
            rid = f"p33_exp3_minlist_{tag}_{d}"
            tasks.append(_task(rid, cfg, tags={"kind": "min_listing", "strategy": tag, "min_listing_days": int(d)}))
            desc[rid] = {"kind": "min_listing", "strategy": tag, "min_listing_days": int(d)}
    # age buckets
    for lo, hi in e3.get("age_buckets_days") or []:
        btag = f"{lo}_{hi}"
        # The theoretical limit model intentionally skips price-limit checks for
        # listing_days < 10 (STAR/ChiNext have no limit in the first 5 days and
        # the main-board first-day 44% cap is not modelled).  Allowing a 0-trading
        # day lower bound lets the strategy buy at limit-up opens during that
        # window, which produced absurd returns (e.g. 655,431,296% for the 0-250
        # bucket).  Enforce listing_days >= 10 so every bucket uses the limit
        # model; the 0-10 day window is excluded and reported as a rule gap.
        eff_lo = max(int(lo), 10)
        variants = [
            ("float_cap", {"strategy": "single_factor_bottom", "factor": "float_market_cap"}),
            ("total_cap", {"strategy": "single_factor_bottom", "factor": "market_cap"}),
            ("low_amount", {"strategy": "low_liquidity", "factor": "amount_mean_20"}),
        ]
        for vtag, kw in variants:
            cfg = _base(exp, min_listing_days=eff_lo, max_listing_days=int(hi), **kw)
            rid = f"p33_exp3_age_{btag}_{vtag}"
            tasks.append(_task(rid, cfg, tags={"kind": "age_bucket", "lo": int(lo), "hi": int(hi), "variant": vtag, "min_listing_days_effective": eff_lo}))
            desc[rid] = {"kind": "age_bucket", "age_lo": int(lo), "age_hi": int(hi), "variant": vtag, "min_listing_days_effective": eff_lo}
        for seed in (e3.get("random_seeds") or [0, 1, 2, 3, 4]):
            cfg = _base(
                exp, min_listing_days=eff_lo, max_listing_days=int(hi),
                strategy="random_selection", random_seed=int(seed), top_n=30,
            )
            rid = f"p33_exp3_age_{btag}_random_s{int(seed)}"
            tasks.append(_task(rid, cfg, seed=int(seed), tags={"kind": "age_bucket", "lo": int(lo), "hi": int(hi), "variant": "random_same_age", "seed": int(seed), "min_listing_days_effective": eff_lo}))
            desc[rid] = {"kind": "age_bucket", "age_lo": int(lo), "age_hi": int(hi), "variant": "random_same_age", "seed": int(seed), "min_listing_days_effective": eff_lo}
    _, job_name = _run_tasks(
        store, exp, "exp3_ipo_age", tasks, force=force, shard=shard,
        spec_extra="age_buckets_v1", job_prefix="exp3_ipo_age", progress_every=10,
    )
    if shard is not None:
        return {"age_buckets": []}
    recs = _collect_records(store, exp, "exp3_ipo_age")
    rows = []
    for rec in recs:
        rid = str(rec["run_id"])
        rows.append(_row_from_record(rec, desc.get(rid, {})))
    # research-side: C's holding share & return contribution by age bucket
    panel = load_panel(store, exp, progress=progress)
    scol = _symbol_col_map(panel)
    age = _factor(panel, "listing_age")
    fwd = execution_aware_forward_returns(panel, 5).astype(np.float64)
    exp0_path = out / "exp0_reproduction.json"
    c_signals = None
    if exp0_path.exists():
        e0 = json.loads(exp0_path.read_text(encoding="utf-8"))
        ad = Path(str(e0["strategies"]["C"].get("artifacts_dir")))
        if (ad / "signals.parquet").exists():
            sig = pl.read_parquet(ad / "signals.parquet").filter(pl.col("selected"))
            c_signals = sig.select(["date", "symbol"]).with_columns(
                pl.col("date").cast(pl.Date), pl.col("symbol").cast(pl.String)
            )
    bucket_defs = [(0, 250), (250, 500), (500, 750), (750, 1250), (1250, 2500), (2500, 99999)]
    contribution: list[dict[str, Any]] = []
    if c_signals is not None and c_signals.height:
        bucket_rows: dict[str, list[dict[str, Any]]] = {}
        for d, grp in c_signals.group_by("date"):
            dd = d[0] if isinstance(d, tuple) else d
            di = panel.date_row(dd)
            if di is None:
                continue
            cols = np.array([scol[s] for s in grp["symbol"].to_list() if s in scol], dtype=np.int64)
            if len(cols) == 0:
                continue
            a = age[di, cols]
            r = fwd[di, cols]
            n_tot = len(cols)
            for lo, hi in bucket_defs:
                m = np.isfinite(a) & (a >= lo) & (a < hi)
                vals = r[m]
                vals = vals[np.isfinite(vals)]
                bucket_rows.setdefault(f"{lo}_{hi}", []).append(
                    {
                        "date": str(dd),
                        "n": int(m.sum()),
                        "share": float(m.sum() / n_tot),
                        "contribution": float(vals.sum() / n_tot) if len(vals) else 0.0,
                        "mean_fwd_5d": float(vals.mean()) if len(vals) else None,
                    }
                )
        for k, rs in bucket_rows.items():
            df = pl.DataFrame(rs, infer_schema_length=None)
            if df.height == 0:
                continue
            n_dates = int(df.height)
            contribution.append(
                {
                    "age_bucket": k,
                    "n_rebalances": n_dates,
                    "avg_holding_share": float(df["share"].mean()),
                    "avg_names_per_rebalance": float(df["n"].mean()),
                    "mean_5d_forward_return_of_bucket_selections": float(df["mean_fwd_5d"].drop_nulls().mean())
                    if df["mean_fwd_5d"].drop_nulls().len()
                    else None,
                    "sum_per_period_contribution": float(df["contribution"].sum()),
                    "avg_contribution_per_rebalance": float(df["contribution"].mean()),
                    "contribution_annualized_approx": float(
                        (1.0 + float(df["contribution"].mean())) ** (252.0 / 5.0) - 1.0
                    ),
                }
            )
    summary = {
        "schema": "phase3_3_exp3_ipo_age_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "engine_rows": rows,
        "age_buckets": contribution,
        "notes": [
            "Listing age = trading-day age since list_date (engine convention sig_list_pos - list_pos).",
            "Age buckets slice the PIT universe with min_listing_days/max_listing_days; all strategies share engine/cost rules.",
            "The 0-250 bucket uses min_listing_days_effective=10 because the theoretical price-limit model skips limit checks for listing_days < 10; including day 0-9 allowed buying at limit-up opens and produced non-credible returns (655,431,296% before the fix; preserved in docs/PHASE3_3_REVIEW.md). The 0-10 day window is a known rule gap.",
            "C holding-share/contribution uses the exp0 C selected names and theoretical equal-weight 5-day execution-aware forward returns (gross, no costs).",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp3_ipo_age.json", _clean(summary))
    _write_parquet(out / "exp3_engine.parquet", rows)
    _write_parquet(out / "exp3_contribution.parquet", contribution)
    return _clean(summary)


# ================================================================== Exp 4
def _classify_reason(reason: str | None) -> str:
    r = str(reason or "")
    if any(k in r for k in ("限售股份上市", "激励股份解禁", "股权分置受限股份上市", "承诺限售")):
        return "unlock"
    if "增发新股上市" in r or "配股上市" in r:
        return "placement"
    if "转增" in r or "送股" in r:
        return "split_bonus"
    if "股权激励" in r or "期权行权" in r:
        return "incentive"
    if "回购" in r or "注销" in r:
        return "buyback"
    if "可转债转股" in r:
        return "convertible"
    return "other_or_unknown"


def run_exp4(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    panel = load_panel(store, exp, progress=progress)
    scol = _symbol_col_map(panel)
    n_days = panel.n_days
    adj_c = panel.adj_close
    valid = panel.valid
    # --- event table from historical float-share change events + cninfo reasons
    from quantlab.experiments.float_shares_audit import (
        _event_table,
        _match_events_to_cninfo,
        load_float_audit_frames,
    )

    frames = load_float_audit_frames(store)
    sh_sz = set(frames["stock_list"].filter(pl.col("exchange").is_in(["SH", "SZ"]))["symbol"].to_list())
    ev = _event_table(frames["fsd"], sh_sz)
    ev = ev.join(
        frames["stock_list"].select(["symbol", "name"]), on="symbol", how="left"
    )
    ev_m = _match_events_to_cninfo(ev, frames["share_capital"])
    if ev_m.height:
        ev_m = ev_m.with_columns(
            pl.col("date").cast(pl.Date).alias("event_date"),
            pl.col("chg").alias("float_change_pct"),
        ).filter((pl.col("event_date") >= pl.date(2016, 1, 1)) & (pl.col("event_date") <= pl.date(2025, 12, 31)))
        ev_m = ev_m.with_columns(
            pl.col("cn_reason").map_elements(_classify_reason, return_dtype=pl.String).alias("event_category")
            if "cn_reason" in ev_m.columns
            else pl.lit("other_or_unknown").alias("event_category")
        )
    # --- Sina restricted-release events (cached from public Sina page)
    unlock_dir = Path(store.settings.artifacts_dir) / "research" / "phase3_3" / "unlocks" / "sina_restricted"
    sina_rows: list[dict[str, Any]] = []
    if unlock_dir.exists():
        for f in sorted(unlock_dir.glob("symbol=*.parquet")):
            try:
                df = pl.read_parquet(f)
            except Exception:  # noqa: BLE001
                continue
            sina_rows.extend(df.to_dicts())
    sina_df = pl.DataFrame(sina_rows, infer_schema_length=None) if sina_rows else pl.DataFrame()

    def _event_metrics(symbol: str, event_date: dt.date) -> dict[str, Any] | None:
        c = scol.get(symbol)
        if c is None:
            return None
        # first valid bar on/after event date
        dpos = int(bisect.bisect_left(panel.calendar, event_date))
        if dpos >= n_days:
            return None
        rows_valid = np.flatnonzero(valid[dpos : min(dpos + 10, n_days), c])
        if len(rows_valid) == 0:
            return None
        r0 = dpos + int(rows_valid[0])
        if r0 < 60 or r0 + 60 >= n_days:
            return None
        p0 = adj_c[r0, c]
        if not np.isfinite(p0) or p0 <= 0:
            return None

        def _car(a: int, b: int) -> float | None:
            pa = adj_c[r0 + a, c]
            pb = adj_c[r0 + b, c]
            if np.isfinite(pa) and np.isfinite(pb) and pa > 0 and pb > 0:
                return float(pb / pa - 1.0)
            return None

        cars = {
            "pre60_to_0": _car(-60, 0),
            "pre20_to_0": _car(-20, 0),
            "pre5_to_0": _car(-5, 0),
            "event_day_to_post1": _car(0, 1),
            "post_0_to_5": _car(0, 5),
            "post_0_to_20": _car(0, 20),
            "post_0_to_60": _car(0, 60),
        }
        vol_pre = float(np.nanmean(panel.volume[r0 - 20 : r0, c]))
        vol_post = float(np.nanmean(panel.volume[r0 : r0 + 20, c]))
        amt_pre = float(np.nanmean(panel.amount[r0 - 20 : r0, c]))
        amt_post = float(np.nanmean(panel.amount[r0 : r0 + 20, c]))
        return {
            "symbol": symbol,
            "event_date": event_date,
            "event_row": r0,
            **{k: v for k, v in cars.items()},
            "volume_20d_after_over_before": (vol_post / vol_pre) if vol_pre > 0 else None,
            "amount_20d_after_over_before": (amt_post / amt_pre) if amt_pre > 0 else None,
        }

    # market EW cumulative return by calendar row for excess CAR
    ew_ret = np.zeros(n_days, dtype=np.float64)
    elig = panel.eligibility(st_source="legacy")
    for r in range(n_days):
        ok = elig[r] & np.isfinite(adj_c[r]) & (adj_c[r] > 0)
        if ok.sum() >= 50:
            # cross-sectional equal-weight daily return
            prev = adj_c[r - 1] if r > 0 else adj_c[r]
            ok = ok & np.isfinite(prev) & (prev > 0)
            if ok.sum() >= 50:
                ew_ret[r] = float(np.mean(adj_c[r, ok] / prev[ok] - 1.0))
    ew_cum = np.cumprod(1.0 + ew_ret)

    event_rows: list[dict[str, Any]] = []
    if ev_m.height:
        for rec in ev_m.select(["symbol", "event_date", "float_change_pct", "event_category", "cn_reason"]).to_dicts():
            m = _event_metrics(str(rec["symbol"]), rec["event_date"])
            if m is None:
                continue
            m.update(
                {
                    "source": "float_shares_daily_change",
                    "float_change_pct": rec.get("float_change_pct"),
                    "event_category": rec.get("event_category"),
                    "reason": rec.get("cn_reason"),
                }
            )
            r0 = m["event_row"]
            for key, a, b in (("pre60_to_0", -60, 0), ("pre20_to_0", -20, 0), ("pre5_to_0", -5, 0), ("post_0_to_5", 0, 5), ("post_0_to_20", 0, 20), ("post_0_to_60", 0, 60)):
                v = m.get(key)
                if v is not None:
                    m[key.replace("_to_", "_excess_")] = float(v - (ew_cum[r0 + b] / ew_cum[r0 + a] - 1.0))
            event_rows.append(m)
    # Sina unlock events (deduped / symbol+date)
    sina_event_count = 0
    if sina_df.height and {"代码", "解禁日期", "解禁数量"} <= set(sina_df.columns):
        sdf = sina_df.rename(
            {
                "代码": "symbol", "名称": "name", "解禁日期": "event_date",
                "解禁数量": "unlock_shares_10k", "解禁股流通市值": "unlock_mv_100m",
                "公告日期": "announcement_date",
            }
        )
        sdf = sdf.with_columns(
            pl.col("symbol").cast(pl.String).str.zfill(6),
            pl.col("event_date").cast(pl.Date, strict=False),
            pl.col("announcement_date").cast(pl.Date, strict=False),
        ).drop_nulls("event_date")
        sdf = sdf.filter((pl.col("event_date") >= pl.date(2016, 1, 1)) & (pl.col("event_date") <= pl.date(2025, 12, 31)))
        sdf = sdf.unique(subset=["symbol", "event_date"], keep="first")
        sina_event_count = int(sdf.height)
        for rec in sdf.to_dicts():
            m = _event_metrics(str(rec["symbol"]), rec["event_date"])
            if m is None:
                continue
            r0 = m["event_row"]
            for key, a, b in (("pre60_to_0", -60, 0), ("pre20_to_0", -20, 0), ("pre5_to_0", -5, 0), ("post_0_to_5", 0, 5), ("post_0_to_20", 0, 20), ("post_0_to_60", 0, 60)):
                v = m.get(key)
                if v is not None:
                    m[key.replace("_to_", "_excess_")] = float(v - (ew_cum[r0 + b] / ew_cum[r0 + a] - 1.0))
            m.update(
                {
                    "source": "sina_restricted_release",
                    "event_category": "sina_unlock",
                    "unlock_shares_10k": rec.get("unlock_shares_10k"),
                    "unlock_mv_100m": rec.get("unlock_mv_100m"),
                    "announcement_date": rec.get("announcement_date"),
                }
            )
            event_rows.append(m)

    def _cluster_t_by_date(vals: np.ndarray, groups: list[dt.date]) -> float | None:
        """One-way cluster-robust t statistic clustering by event date (events on
        the same calendar date share cross-sectional shocks; a plain iid/HAC t over
        the unordered event cross-section overstates significance)."""
        n = len(vals)
        if n < 2:
            return None
        mean = float(np.mean(vals))
        sums: dict[dt.date, float] = {}
        for v, g in zip(vals, groups, strict=True):
            sums[g] = sums.get(g, 0.0) + (float(v) - mean)
        ng = len(sums)
        if ng < 2:
            return None
        var = (ng / (ng - 1.0)) * sum(s * s for s in sums.values()) / (n * n)
        if var <= 0:
            return None
        return float(mean / math.sqrt(var))

    # aggregate event stats by source & category
    def _agg(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        if not rows:
            return []
        df = pl.DataFrame(rows, infer_schema_length=None)
        out_rows = []
        keys = ["pre60_to_0", "pre20_to_0", "pre5_to_0", "event_day_to_post1", "post_0_to_5", "post_0_to_20", "post_0_to_60",
                "pre60_excess_0", "pre20_excess_0", "pre5_excess_0", "post_0_excess_5", "post_0_excess_20", "post_0_excess_60",
                "volume_20d_after_over_before", "amount_20d_after_over_before"]
        for (src, cat), g in df.group_by(["source", "event_category"]):
            r = {"source": src, "event_category": cat, "n_events": int(g.height), "n_event_dates": int(g["event_date"].n_unique())}
            for k in keys:
                if k not in g.columns:
                    continue
                kv = g.select([pl.col(k).cast(pl.Float64), pl.col("event_date")]).drop_nulls(k)
                if kv.height == 0:
                    continue
                arr = kv[k].to_numpy()
                dts = kv["event_date"].to_list()
                mask = np.isfinite(arr)
                vals = arr[mask]
                groups = [dts[i] for i in np.flatnonzero(mask)]
                if len(vals) == 0:
                    continue
                nw = newey_west_tstat(vals, lag=5)
                r[f"{k}_mean"] = float(np.mean(vals))
                r[f"{k}_median"] = float(np.median(vals))
                r[f"{k}_t"] = nw["t"]
                r[f"{k}_t_cluster_date"] = _cluster_t_by_date(vals, groups)
            out_rows.append(r)
        return sorted(out_rows, key=lambda x: (str(x["source"]), str(x["event_category"])))

    stats = _agg(event_rows)

    # --- Does C profit before float expansion? forward-return by days to next event
    exp0_path = out / "exp0_reproduction.json"
    before_after: list[dict[str, Any]] = []
    if exp0_path.exists():
        e0 = json.loads(exp0_path.read_text(encoding="utf-8"))
        ad = Path(str(e0["strategies"]["C"].get("artifacts_dir")))
        if (ad / "signals.parquet").exists():
            sig = pl.read_parquet(ad / "signals.parquet").filter(pl.col("selected")).select(["date", "symbol"])
            # events date sorted per symbol (float change events + sina unlocks)
            ev_dates: dict[str, list[int]] = {}
            if ev_m.height:
                for r in ev_m.select(["symbol", "event_date"]).unique().to_dicts():
                    ev_dates.setdefault(str(r["symbol"]), []).append(int(r["event_date"].toordinal()))
            if sina_df.height and {"代码", "解禁日期"} <= set(sina_df.columns):
                for r in sina_df.select(["代码", "解禁日期"]).drop_nulls().to_dicts():
                    sym = str(r["代码"]).zfill(6)
                    if isinstance(r["解禁日期"], dt.date):
                        ev_dates.setdefault(sym, []).append(int(r["解禁日期"].toordinal()))
            for v in ev_dates.values():
                v.sort()
            fwd5 = execution_aware_forward_returns(panel, 5).astype(np.float64)
            cal_ord_arr = np.array([d.toordinal() for d in panel.calendar], dtype=np.int64)

            def _row_of_ord(ordinal: int) -> int:
                pos = int(np.searchsorted(cal_ord_arr, ordinal))
                if pos < len(panel.calendar) and cal_ord_arr[pos] == ordinal:
                    return pos
                return min(pos, len(panel.calendar) - 1)

            # Windows are trading-day distances to the nearest event; each
            # selected row is assigned to exactly one bucket (pre if the next
            # event is closer, else post), so shares sum to 1.
            pre_buckets = ((0, 5, "pre_unlock_5_to_0"), (5, 20, "pre_unlock_20_to_5"), (20, 60, "pre_unlock_60_to_20"))
            post_buckets = ((0, 5, "post_unlock_0_to_5"), (5, 20, "post_unlock_5_to_20"), (20, 60, "post_unlock_20_to_60"))
            buckets = {
                "pre_unlock_60_to_20": (20, 60),
                "pre_unlock_20_to_5": (5, 20),
                "pre_unlock_5_to_0": (0, 5),
                "post_unlock_0_to_5": (0, 5),
                "post_unlock_5_to_20": (5, 20),
                "post_unlock_20_to_60": (20, 60),
                "other_no_near_event": None,
            }
            acc: dict[str, list[float]] = {k: [] for k in buckets}
            acc_w: dict[str, float] = {k: 0.0 for k in buckets}
            n_total = 0
            for rec in sig.to_dicts():
                dd = rec["date"]
                sym = str(rec["symbol"])
                di = panel.date_row(dd)
                c = scol.get(sym)
                if di is None or c is None:
                    continue
                val = fwd5[di, c]
                if not np.isfinite(val):
                    continue
                n_total += 1
                ord_d = dd.toordinal()
                dates = ev_dates.get(sym, [])
                # an event dated on the signal day is already effective/observable at
                # that close: strictly-future events drive d_next, and a same-day event
                # yields d_prev = 0 (post bucket), never pre_unlock_5_to_0.
                pos_prev = bisect.bisect_right(dates, ord_d) - 1
                pos_next = pos_prev + 1
                d_next = (_row_of_ord(dates[pos_next]) - di) if pos_next < len(dates) else None
                d_prev = (di - _row_of_ord(dates[pos_prev])) if pos_prev >= 0 else None
                # use the nearest event only (if tied, prefer pre)
                bucket = "other_no_near_event"
                if d_next is not None and (d_prev is None or d_next <= d_prev):
                    for lo, hi, name in pre_buckets:
                        if lo <= d_next < hi:
                            bucket = name
                            break
                elif d_prev is not None:
                    for lo, hi, name in post_buckets:
                        if lo <= d_prev < hi:
                            bucket = name
                            break
                acc[bucket].append(float(val))
                acc_w[bucket] += float(val)
            for k in buckets:
                v = np.array(acc[k], dtype=np.float64)
                before_after.append(
                    {
                        "bucket": k,
                        "n_selected_rows": int(len(v)),
                        "holding_share": float(len(v) / max(n_total, 1)),
                        "mean_5d_forward_return": float(np.mean(v)) if len(v) else None,
                        "median_5d_forward_return": float(np.median(v)) if len(v) else None,
                        "sum_contribution": float(acc_w[k]),
                        "annualized_approx": float((1.0 + np.mean(v)) ** (252.0 / 5.0) - 1.0) if len(v) else None,
                    }
                )

    event_out = out / "exp4"
    event_out.mkdir(parents=True, exist_ok=True)
    _write_parquet(event_out / "events.parquet", pl.DataFrame(event_rows, infer_schema_length=None) if event_rows else pl.DataFrame())
    _write_parquet(event_out / "event_stats.parquet", pl.DataFrame(stats, infer_schema_length=None) if stats else pl.DataFrame())
    _write_parquet(event_out / "c_before_after_unlock.parquet", pl.DataFrame(before_after, infer_schema_length=None) if before_after else pl.DataFrame())
    if sina_df.height:
        _write_parquet(event_out / "sina_unlocks_raw.parquet", sina_df)
    payload = {
        "schema": "phase3_3_exp4_unlock_events_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "public_source_probes": {
            "sina_restricted_release_queue": {
                "interface": "ak.stock_restricted_release_queue_sina(symbol='sh600000')",
                "observed_columns": ["代码", "名称", "解禁日期", "解禁数量", "解禁股流通市值", "上市批次", "公告日期"],
                "observed_semantics": "解禁数量 unit 万股; 解禁股流通市值 unit 亿元; 公告日期 is often the original listing announcement date for IPO lock-ups (known years in advance), not the actual close-to-unlock announcement.",
                "note": "Used for post-hoc event study only; no future share change enters selection. Coverage limited to symbols fetched into artifacts/research/phase3_3/unlocks/sina_restricted.",
            },
            "eastmoney_restricted_release_detail": {
                "interface": "ak.stock_restricted_release_detail_em(start_date, end_date)",
                "status": "not_used",
                "note": "Eastmoney push2 endpoints were rate-limited during Phase 3.3 probing; historical announcement/revised dates not verified and not used.",
            },
            "warehouse_share_capital_reasons": "cninfo change_reason matched to Sina float-share step events (post-hoc classification).",
        },
        "n_float_change_events_2016_2025": int(ev_m.height) if ev_m.height else 0,
        "n_sina_unlock_events_cached": int(sina_event_count),
        "n_event_metrics_rows": len(event_rows),
        "event_stats": stats,
        "c_before_after_unlock": before_after,
        "notes": [
            "All event windows are post-hoc event studies; historical float-share change events and unlock announcements are NOT used as selection signals.",
            "Returns use adjusted closes (total-return proxy); excess subtracts the equal-weight eligible-universe return over the same calendar window.",
            "Event date = first valid bar on/after the share-change effective date / unlock date.",
            "Event-date clustering: *_t is the legacy Newey-West t over the unordered event cross-section (ignores same-day clustering; overstated); *_t_cluster_date is the one-way cluster-robust t clustering by event date and is the preferred inference.",
            "For C before/after attribution, an event dated on the signal day counts as d_prev=0 (post bucket); only strictly later events drive pre-window distances.",
            "Volume/amount change = mean 20 trading days after / mean 20 trading days before.",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp4_unlock_events.json", _clean(payload))
    return _clean({"events": event_rows, **{k: payload[k] for k in ("event_stats", "c_before_after_unlock", "n_float_change_events_2016_2025", "n_sina_unlock_events_cached")}})


# ================================================================== Exp 5
def _ensure_exp0(store: DataStore, exp: dict[str, Any], force: bool = False) -> dict[str, Any]:
    out = exp_out(store, exp)
    p = out / "exp0_reproduction.json"
    if force or not p.exists():
        from quantlab.experiments.phase33 import run_exp0

        run_exp0(store, exp, force=force)
    return json.loads(p.read_text(encoding="utf-8"))


def _exp0_art(store: DataStore, exp: dict[str, Any], sid: str = "C") -> Path:
    e0 = _ensure_exp0(store, exp)
    ad = e0["strategies"][sid].get("artifacts_dir")
    if not ad:
        raise QuantlabError(f"exp0 {sid} missing artifacts_dir")
    return Path(str(ad))


def run_exp5(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    art = _exp0_art(store, exp, "C")
    trades = pl.read_parquet(art / "trades.parquet")
    positions = pl.read_parquet(art / "positions.parquet")
    ca = pl.read_parquet(art / "corporate_actions.parquet")
    daily = pl.read_parquet(art / "daily.parquet")
    initial = float((exp.get("base_config") or {}).get("initial_capital", 1_000_000.0))
    final_nav = float(daily["nav"][-1])
    total_pnl = final_nav - initial

    def _z(df: pl.DataFrame, col: str, alias: str) -> pl.DataFrame:
        if col in df.columns:
            return df.with_columns(pl.col(col).cast(pl.Float64).fill_null(0.0).alias(alias))
        return df.with_columns(pl.lit(0.0, dtype=pl.Float64).alias(alias))

    sells = trades.filter(pl.col("side") == "SELL")
    realized = _z(
        sells.group_by("symbol").agg(pl.col("realized_pnl").sum(), pl.len().alias("n_sell")),
        "realized_pnl", "realized_pnl",
    ) if sells.height else pl.DataFrame(schema={"symbol": pl.String, "realized_pnl": pl.Float64, "n_sell": pl.UInt32})
    buys_n = trades.filter(pl.col("side") == "BUY").group_by("symbol").agg(pl.len().alias("n_buy")) if trades.height else pl.DataFrame(schema={"symbol": pl.String, "n_buy": pl.UInt32})
    delist = ca.filter((pl.col("portfolio") == "strategy") & (pl.col("event_type") == "delisted_settlement"))
    drows = []
    for r in delist.to_dicts():
        sub = positions.filter((pl.col("symbol") == r["symbol"]) & (pl.col("date") <= r["date"])).sort("date")
        cb = float(sub["cost_basis"][-1]) if sub.height else 0.0
        drows.append({"symbol": r["symbol"], "delist_proceeds": float(r["net_cash"]), "delist_cost_basis": cb, "delist_pnl": float(r["net_cash"]) - cb})
    delist_df = pl.DataFrame(drows, schema={"symbol": pl.String, "delist_proceeds": pl.Float64, "delist_cost_basis": pl.Float64, "delist_pnl": pl.Float64}) if drows else pl.DataFrame(schema={"symbol": pl.String, "delist_proceeds": pl.Float64, "delist_cost_basis": pl.Float64, "delist_pnl": pl.Float64})
    div = ca.filter((pl.col("portfolio") == "strategy") & pl.col("event_type").is_in(["dividend", "dividend_and_bonus"]))
    div_df = div.group_by("symbol").agg(pl.col("net_cash").sum().alias("dividends")) if div.height else pl.DataFrame(schema={"symbol": pl.String, "dividends": pl.Float64})
    last_date = positions["date"].max()
    last_pos = positions.filter(pl.col("date") == last_date)
    unreal_df = last_pos.select(
        pl.col("symbol"),
        pl.col("unrealized_pnl").cast(pl.Float64).alias("unrealized_final"),
        pl.col("shares").cast(pl.Float64).alias("final_shares"),
    )
    hold_days = positions.group_by("symbol").agg(pl.len().alias("holding_days"))
    first_buy = trades.filter(pl.col("side") == "BUY").group_by("symbol").agg(pl.col("date").min().alias("first_buy_date"))
    last_sell = sells.group_by("symbol").agg(pl.col("date").max().alias("last_sell_date"))
    buy_amt = trades.filter(pl.col("side") == "BUY").group_by("symbol").agg(pl.col("notional").sum().alias("buy_amount"))
    sell_amt = sells.group_by("symbol").agg(pl.col("notional").sum().alias("sell_amount"))
    costs = trades.group_by("symbol").agg(
        (pl.col("commission").sum() + pl.col("stamp_duty").sum() + pl.col("transfer_fee").sum() + pl.col("slippage_cost").sum()).alias("total_costs")
    )
    all_syms = sorted(set(positions["symbol"].to_list()) | set(trades["symbol"].to_list()))
    sym = pl.DataFrame({"symbol": all_syms})
    for df in (realized, buys_n, delist_df, div_df, unreal_df, hold_days, first_buy, last_sell, buy_amt, sell_amt, costs):
        if df is not None and df.height:
            sym = sym.join(df, on="symbol", how="left")
    for col in ("realized_pnl", "n_sell", "n_buy", "delist_proceeds", "delist_cost_basis", "delist_pnl", "dividends", "unrealized_final", "final_shares", "holding_days", "buy_amount", "sell_amount", "total_costs"):
        if col not in sym.columns:
            sym = sym.with_columns(pl.lit(0.0).alias(col))
        sym = sym.with_columns(pl.col(col).fill_null(0.0))
    sym = sym.with_columns(
        (pl.col("realized_pnl") + pl.col("delist_pnl") + pl.col("dividends") + pl.col("unrealized_final")).alias("total_pnl"),
        (pl.col("n_sell").cast(pl.Int64) + pl.col("n_buy").cast(pl.Int64)).alias("trade_count"),
    )
    # enrich metadata
    sl = store.read_dataset("stock_list").select(["symbol", "name", "exchange", "board", "list_date"])
    dl = store.read_dataset("delistings").select(["symbol", "delist_date"])
    namech = store.read_dataset("name_changes") if store.has_rows("name_changes") else pl.DataFrame()
    if namech.height and {"symbol", "name_after", "change_date"} <= set(namech.columns):
        names_hist = namech.sort("change_date").group_by("symbol").agg(
            pl.col("name_after").unique(maintain_order=True).alias("historical_names")
        )
        # historical names were not backfilled into stock_list; list all recorded names
    else:
        names_hist = pl.DataFrame(schema={"symbol": pl.String, "historical_names": pl.List(pl.String)})
    sym = sym.join(sl, on="symbol", how="left").join(dl, on="symbol", how="left")
    if names_hist.height:
        sym = sym.join(names_hist, on="symbol", how="left")
    else:
        sym = sym.with_columns(pl.lit(None, dtype=pl.List(pl.String)).alias("historical_names"))
    # ST exposure while held (BaoStock intervals) and float change events while held
    tsh = store.read_dataset("trading_status_history") if store.has_rows("trading_status_history") else pl.DataFrame()
    st_intervals: dict[str, list[tuple[dt.date, dt.date]]] = {}
    if tsh.height and {"symbol", "event_type", "start_date", "end_date"} <= set(tsh.columns):
        for r in tsh.filter(pl.col("event_type") == "st").to_dicts():
            if isinstance(r["start_date"], dt.date):
                st_intervals.setdefault(str(r["symbol"]), []).append(
                    (r["start_date"], r["end_date"] if isinstance(r["end_date"], dt.date) else dt.date(2100, 1, 1))
                )
    fsd_syms = store.read_dataset("float_shares_daily", symbols=all_syms)
    float_events: dict[str, list[tuple[dt.date, float]]] = {}
    if fsd_syms.height:
        fs = fsd_syms.sort(["symbol", "date"]).with_columns(
            (pl.col("float_shares") / pl.col("float_shares").shift(1).over("symbol") - 1).alias("chg")
        )
        for r in fs.filter(pl.col("chg").abs() > 1e-9).select(["symbol", "date", "chg"]).to_dicts():
            float_events.setdefault(str(r["symbol"]), []).append((r["date"], float(r["chg"])))
    span = positions.group_by("symbol").agg(pl.col("date").min().alias("hold_start"), pl.col("date").max().alias("hold_end"))
    sym = sym.join(span, on="symbol", how="left")
    st_days = []
    ev_counts = []
    for r in sym.select(["symbol", "hold_start", "hold_end"]).to_dicts():
        s0, s1 = r["hold_start"], r["hold_end"]
        n_st = 0
        if isinstance(s0, dt.date) and isinstance(s1, dt.date):
            for a, b in st_intervals.get(str(r["symbol"]), []):
                lo = max(a, s0)
                hi = min(b, s1)
                if hi >= lo:
                    n_st += (hi - lo).days + 1
        st_days.append(n_st)
        ev_counts.append(
            sum(1 for d, _ in float_events.get(str(r["symbol"]), []) if isinstance(s0, dt.date) and isinstance(s1, dt.date) and s0 <= d <= s1)
        )
    sym = sym.with_columns(
        pl.Series("st_calendar_days_while_held", st_days, dtype=pl.Int64),
        pl.Series("float_share_change_events_while_held", ev_counts, dtype=pl.Int64),
    )
    sym = sym.with_columns((pl.col("total_pnl") / total_pnl).alias("contribution_pct"))
    reconciled = float(sym["total_pnl"].sum())

    def _conc(col: str) -> dict[str, Any]:
        pos = sym.filter(pl.col(col) > 0).sort(col, descending=True)
        tot_pos = float(pos[col].sum()) if pos.height else 0.0
        abs_sum = float(sym[col].abs().sum())
        out_k = {}
        for k in (1, 5, 10, 20, 50, 100):
            top = float(pos.head(k)[col].sum()) if pos.height else 0.0
            out_k[str(k)] = {
                "sum": top,
                "share_of_positive": (top / tot_pos) if tot_pos > 0 else None,
                "share_of_total_pnl": (top / total_pnl) if total_pnl != 0 else None,
                "share_of_abs_pnl": (top / abs_sum) if abs_sum > 0 else None,
            }
        hhi_pos = float(((pos[col] / tot_pos) ** 2).sum()) if tot_pos > 0 else None
        hhi_abs = float(((sym[col].abs() / abs_sum) ** 2).sum()) if abs_sum > 0 else None
        return {"top_k": out_k, "hhi_positive": hhi_pos, "hhi_absolute": hhi_abs}

    # exclusion fixed and reruns
    ns = [int(x) for x in ((exp.get("exp5") or {}).get("exclude_top_ns") or [1, 5, 10, 20, 50, 100])]
    sorted_syms = sym.sort("total_pnl", descending=True)["symbol"].to_list()
    fixed_rows = []
    for k in ns:
        excl = set(sorted_syms[:k])
        keep = sym.filter(~pl.col("symbol").is_in(list(excl)))
        resid = float(keep["total_pnl"].sum())
        fixed_rows.append(
            {
                "exclude_top_n": k,
                "excluded_symbols": sorted(excl),
                "residual_pnl": resid,
                "residual_cumulative_return": resid / initial,
                "residual_annualized_approx": float((1.0 + resid / initial) ** (1.0 / 10.0) - 1.0),
            }
        )
    rerun_ns = [int(x) for x in ((exp.get("exp5") or {}).get("run_rerun_exclusions") or [1, 5, 10, 20, 50])]
    all_syms_universe = sorted(
        set(store.read_dataset("stock_list")["symbol"].to_list())
        | set(store.read_dataset("delistings")["symbol"].to_list())
    )
    tasks = []
    for k in rerun_ns:
        excl = set(sorted_syms[:k])
        keep = tuple(s for s in all_syms_universe if s not in excl)
        cfg = _c_base(exp, universe_symbols=keep)
        tasks.append(_task(f"p33_exp5_excl_top{k}", cfg, tags={"exclude_top_n": k}))
    _, job = _run_tasks(store, exp, "exp5_exclusions", tasks, force=force, spec_extra="excl_v1", job_prefix="exp5_exclusions")
    recs = _collect_records(store, exp, "exp5_exclusions")
    rerun_rows = []
    for rec in recs:
        m = rec.get("metrics") or {}
        rid = str(rec["run_id"])
        k = int(rid.split("top")[-1])
        rerun_rows.append(
            {
                "exclude_top_n": k,
                "excluded_symbols": sorted_syms[:k],
                "cumulative_return": m.get("cumulative_return"),
                "annualized_return": m.get("annualized_return"),
                "sharpe": m.get("sharpe"),
                "max_drawdown": m.get("max_drawdown"),
                "total_costs": m.get("total_costs"),
                "avg_position_count": m.get("avg_position_count"),
            }
        )
    rerun_rows.sort(key=lambda r: r["exclude_top_n"])

    pnl_cols = [
        "symbol", "name", "exchange", "board", "list_date", "delist_date", "historical_names",
        "first_buy_date", "last_sell_date", "hold_start", "hold_end", "holding_days",
        "buy_amount", "sell_amount", "dividends", "total_costs", "realized_pnl",
        "delist_pnl", "unrealized_final", "total_pnl", "contribution_pct", "trade_count",
        "n_buy", "n_sell", "st_calendar_days_while_held", "float_share_change_events_while_held",
    ]
    for c in pnl_cols:
        if c not in sym.columns:
            sym = sym.with_columns(pl.lit(None).alias(c))
    sym_out = sym.select(pnl_cols).sort("total_pnl", descending=True)
    top100_profit = sym_out.head(100)
    top100_loss = sym_out.sort("total_pnl").head(100)

    hold_df = positions.group_by("symbol").agg(
        pl.col("market_value").mean().alias("avg_market_value"),
        pl.col("weight").mean().alias("avg_weight"),
    )
    top100_profit = top100_profit.join(hold_df, on="symbol", how="left", suffix="_h")
    top100_loss = top100_loss.join(hold_df, on="symbol", how="left", suffix="_h")

    sell_pnls = sells["realized_pnl"].to_numpy().astype(np.float64) if sells.height else np.array([])
    wins = sell_pnls[sell_pnls > 0]
    losses = sell_pnls[sell_pnls < 0]
    payload = {
        "schema": "phase3_3_exp5_attribution_v1",
        "research_stage": "exploratory",
        "run_id": "p33_exp0_C",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "total_pnl": total_pnl,
        "final_nav": final_nav,
        "per_symbol_pnl_sum": reconciled,
        "reconciliation_diff": reconciled - total_pnl,
        "n_distinct_symbols": len(all_syms),
        "n_winning_symbols": int((sym["total_pnl"] > 0).sum()),
        "n_losing_symbols": int((sym["total_pnl"] < 0).sum()),
        "n_flat_symbols": int((sym["total_pnl"] == 0).sum()),
        "trade_stats": {
            "n_trades_total": int(trades.height),
            "n_buy_trades": int((trades["side"] == "BUY").sum()),
            "n_sell_trades": int(len(sell_pnls)),
            "n_winning_sell_trades": int(len(wins)),
            "n_losing_sell_trades": int(len(losses)),
            "win_rate_sell_trades": float(len(wins) / len(sell_pnls)) if len(sell_pnls) else None,
            "max_single_trade_profit": float(sell_pnls.max()) if len(sell_pnls) else None,
            "max_single_trade_loss": float(sell_pnls.min()) if len(sell_pnls) else None,
            "avg_winning_trade": float(wins.mean()) if len(wins) else None,
            "avg_losing_trade": float(losses.mean()) if len(losses) else None,
            "profit_loss_ratio": float(wins.mean() / abs(losses.mean())) if len(wins) and len(losses) and losses.mean() != 0 else None,
        },
        "concentration": _conc("total_pnl"),
        "concentration_realized_only": _conc("realized_pnl"),
        "exclusion_fixed_pnl": fixed_rows,
        "exclusion_rerun": rerun_rows,
        "top10_symbols": sym_out.head(10).select(["symbol", "name", "total_pnl", "contribution_pct"]).to_dicts(),
        "bottom10_symbols": sym_out.sort("total_pnl").head(10).select(["symbol", "name", "total_pnl", "contribution_pct"]).to_dicts(),
        "notes": [
            "Per-symbol total P&L = realised sell P&L + delisting settlement P&L + dividends (net cash) + terminal unrealised P&L; sum reconciles to final NAV - initial capital.",
            "Exclusion-fixed and exclusion-rerun use future information (which names turned out to be top contributors) and are POST-HOC diagnostics only, not tradable strategies.",
            "st_calendar_days_while_held counts calendar days overlapping BaoStock ST intervals while the symbol was held (coverage SH/SZ partial; unknown≠non-ST).",
            "historical_names lists names from SZSE name-change records (not backfilled into signals); current name from stock_list.",
            "Contribution percentages use total NAV P&L as denominator.",
        ],
        **_fp_meta(),
    }
    out.mkdir(parents=True, exist_ok=True)
    _write_json(out / "exp5_attribution.json", _clean(payload))
    _write_parquet(out / "exp5_symbol_pnl.parquet", sym_out)
    _write_parquet(out / "exp5_top100_profit.parquet", top100_profit)
    _write_parquet(out / "exp5_top100_loss.parquet", top100_loss)
    _write_parquet(out / "exp5_exclusion_fixed.parquet", fixed_rows)
    _write_parquet(out / "exp5_exclusion_rerun.parquet", [{k: v for k, v in r.items() if not isinstance(v, list)} for r in rerun_rows])
    return _clean(payload)


# ================================================================== Exp 6
def _index_returns(store: DataStore, symbol: str, start: dt.date, end: dt.date) -> float | None:
    if not store.has_rows("index_bars"):
        return None
    ib = store.read_dataset("index_bars", start=start, end=end)
    if ib.height == 0 or "symbol" not in ib.columns:
        return None
    sub = ib.filter(pl.col("symbol") == symbol).sort("date")
    if sub.height < 2:
        return None
    c0 = sub["close"].drop_nulls()
    if len(c0) < 2 or c0[0] <= 0:
        return None
    return float(c0[-1] / c0[0] - 1.0)


def _forced_no_sell_stress(
    daily: pl.DataFrame,
    trades: pl.DataFrame,
    bars: pl.DataFrame,
    n_days_list: list[int],
) -> list[dict[str, Any]]:
    """Post-hoc forced-no-sell stress overlay (artificial scenario, not engine).

    For each SELL order executed on day t, assume the sale is blocked and instead
    executes at the first valid open N trading days later (if no bar, extended up
    to N+10 rows to the last valid close/open).  While blocked the shares remain
    marked to market with daily closes; cash proceeds are delayed.  NAV(t) =
    engine NAV(t) + cumulative mark-to-market difference of blocked sells.
    """
    if bars.height == 0 or trades.height == 0:
        return []
    dates = sorted(daily["date"].to_list())
    date_idx = {d: i for i, d in enumerate(dates)}
    close_map: dict[str, dict[dt.date, float]] = {}
    open_map: dict[str, dict[dt.date, float]] = {}
    for r in bars.select(["symbol", "date", "open", "close"]).to_dicts():
        if r["close"] is not None:
            close_map.setdefault(str(r["symbol"]), {})[r["date"]] = float(r["close"])
        if r["open"] is not None:
            open_map.setdefault(str(r["symbol"]), {})[r["date"]] = float(r["open"])
    sells = trades.filter(pl.col("side") == "SELL")
    nav0 = daily["nav"].to_numpy().astype(np.float64)
    out = []
    for n in n_days_list:
        delta_daily = np.zeros(len(dates), dtype=np.float64)
        pending: dict[int, list[tuple[str, int, float]]] = {}
        # schedule exits
        for r in sells.to_dicts():
            sym = str(r["symbol"])
            i0 = date_idx.get(r["date"])
            if i0 is None:
                continue
            target_i = min(len(dates) - 1, i0 + int(n))
            # find first valid open at/after target_i (up to 10 extra rows)
            exit_price = None
            exit_i = target_i
            for j in range(target_i, min(len(dates), target_i + 11)):
                p = open_map.get(sym, {}).get(dates[j])
                if p is not None and p > 0:
                    exit_price = p
                    exit_i = j
                    break
            if exit_price is None:
                # fallback last close between i0 and target_i+10
                for j in range(min(len(dates) - 1, target_i + 10), i0 - 1, -1):
                    p = close_map.get(sym, {}).get(dates[j])
                    if p is not None and p > 0:
                        exit_price = p
                        exit_i = j
                        break
            if exit_price is None:
                exit_price = float(r["exec_price"])
                exit_i = target_i
            shares = float(r["shares"])
            entry = float(r["exec_price"])
            pending.setdefault(i0, []).append((sym, int(exit_i), shares))
            _ = entry
        # simulate mark-to-market path per trade
        for r in sells.to_dicts():
            sym = str(r["symbol"])
            i0 = date_idx.get(r["date"])
            if i0 is None:
                continue
            shares = float(r["shares"])
            entry = float(r["exec_price"])
            target_i = min(len(dates) - 1, i0 + int(n))
            exit_price = None
            exit_i = target_i
            for j in range(target_i, min(len(dates), target_i + 11)):
                p = open_map.get(sym, {}).get(dates[j])
                if p is not None and p > 0:
                    exit_price = p
                    exit_i = j
                    break
            if exit_price is None:
                for j in range(min(len(dates) - 1, target_i + 10), i0 - 1, -1):
                    p = close_map.get(sym, {}).get(dates[j])
                    if p is not None and p > 0:
                        exit_price = p
                        exit_i = j
                        break
            if exit_price is None:
                exit_price = entry
                exit_i = target_i
            # daily incremental MTM: unrealized P&L relative to the blocked sale
            # price is a flow accrued each day (never a level added repeatedly).
            # On the delayed exit day the remaining difference to the exit open is added.
            prev_mk = entry
            for j in range(i0, min(exit_i, len(dates))):
                mk = close_map.get(sym, {}).get(dates[j])
                if mk is not None and mk > 0:
                    delta_daily[j] += shares * (mk - prev_mk)
                    prev_mk = mk
            delta_daily[min(exit_i, len(dates) - 1)] += shares * (exit_price - prev_mk)
        nav = nav0 + np.cumsum(delta_daily)
        rets = nav[1:] / nav[:-1] - 1.0
        peak = np.maximum.accumulate(nav)
        mdd = float(np.min(nav / peak - 1.0))
        years = len(rets) / 252.0
        ann = float((nav[-1] / nav[0]) ** (1.0 / years) - 1.0) if years > 0 and nav[-1] > 0 else None
        vol = float(np.std(rets, ddof=1) * np.sqrt(252.0)) if len(rets) > 1 else None
        out.append(
            {
                "scenario": f"forced_no_sell_{n}d_posthoc_overlay",
                "blocked_sell_days": int(n),
                "cumulative_return": float(nav[-1] / nav[0] - 1.0),
                "annualized_return": ann,
                "sharpe": float(ann / vol) if ann is not None and vol else None,
                "max_drawdown": mdd,
                "final_nav": float(nav[-1]),
                "note": "Artificial post-hoc stress overlay on observed SELL trades (delayed exit at first valid open N trading days later, marked-to-market in between); not an engine backtest.",
            }
        )
    return out


def run_exp6(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    art = _exp0_art(store, exp, "C")
    daily = pl.read_parquet(art / "daily.parquet")
    positions = pl.read_parquet(art / "positions.parquet")
    trades = pl.read_parquet(art / "trades.parquet")
    orders = pl.read_parquet(art / "orders.parquet")
    rejected = pl.read_parquet(art / "rejected_orders.parquet")
    initial = float((exp.get("base_config") or {}).get("initial_capital", 1_000_000.0))
    daily = daily.sort("date")
    nav = daily["nav"].to_numpy().astype(np.float64)
    dates = daily["date"].to_list()
    rets = np.zeros(len(nav))
    rets[1:] = nav[1:] / nav[:-1] - 1.0
    daily = daily.with_columns(pl.Series("ret", rets))
    e2 = exp.get("exp6") or {}

    years = sorted({d.year for d in dates})
    yearly: list[dict[str, Any]] = []
    prev_end = initial
    for yr in years:
        sub = daily.filter(pl.col("date").dt.year() == yr)
        if sub.height == 0:
            continue
        nav_y = sub["nav"].to_numpy().astype(np.float64)
        r_y = sub["ret"].to_numpy().astype(np.float64)
        start_nav = prev_end
        end_nav = float(nav_y[-1])
        yr_ret = end_nav / start_nav - 1.0 if start_nav > 0 else None
        peak = np.maximum.accumulate(np.concatenate([[start_nav], nav_y]))[1:]
        mdd = float(np.min(nav_y / peak - 1.0))
        vol = float(np.std(r_y, ddof=1) * np.sqrt(252.0)) if len(r_y) > 1 else None
        sharpe = float((yr_ret - 0.0) / vol) if yr_ret is not None and vol else None
        y0, y1 = dt.date(yr, 1, 1), dt.date(yr, 12, 31)
        ew_nav = sub["benchmark_ew_nav"].to_numpy().astype(np.float64)
        ew_ret = float(ew_nav[-1] / ew_nav[0] - 1.0) if len(ew_nav) > 1 else None
        idx_nav = sub["benchmark_index_nav"].to_numpy()
        idx_ret = None
        vals = [v for v in idx_nav if v is not None and np.isfinite(v)]
        if len(vals) > 1:
            idx_ret = float(vals[-1] / vals[0] - 1.0)
        csi1000 = _index_returns(store, "000852", y0, y1)
        csi2000 = _index_returns(store, "932000", y0, y1)
        yearly.append(
            {
                "year": int(yr),
                "start_assets": float(start_nav),
                "end_assets": end_nav,
                "return": yr_ret,
                "max_drawdown": mdd,
                "annualized_volatility": vol,
                "sharpe": sharpe,
                "csi500_return": idx_ret,
                "csi1000_return": csi1000,
                "csi2000_return": csi2000,
                "equal_weight_return": ew_ret,
                "excess_vs_equal_weight": (yr_ret - ew_ret) if yr_ret is not None and ew_ret is not None else None,
                "turnover_notional": float(sub["traded_notional"].sum()),
                "turnover_ratio_of_avg_nav": float(sub["traded_notional"].sum() / max(float(np.mean(nav_y)), 1e-9)),
                "avg_positions": float(sub["n_positions"].mean()),
                "total_costs": float(
                    sub["commission"].sum() + sub["stamp_duty"].sum() + sub["transfer_fee"].sum() + sub["slippage_cost"].sum()
                ),
                "trade_count": int(sub["trade_count"].sum()),
            }
        )
        prev_end = end_nav

    # yearly selected characteristics from signals + panel
    panel = load_panel(store, exp, progress=progress)
    scol = _symbol_col_map(panel)
    factors = {
        "float_market_cap": _factor(panel, "float_market_cap"),
        "market_cap": _factor(panel, "market_cap"),
        "float_ratio": _factor(panel, "float_ratio"),
        "listing_age": _factor(panel, "listing_age"),
        "amount_mean_20": _factor(panel, "amount_mean_20"),
    }
    sig = pl.read_parquet(art / "signals.parquet").filter(pl.col("selected"))
    char_by_year: dict[int, list[dict[str, float]]] = {}
    for rec in sig.select(["date", "symbol"]).to_dicts():
        d = rec["date"]
        c = scol.get(str(rec["symbol"]))
        di = panel.date_row(d)
        if c is None or di is None:
            continue
        row = {}
        for k, arr in factors.items():
            v = arr[di, c]
            if np.isfinite(v):
                row[k] = float(v)
        char_by_year.setdefault(d.year, []).append(row)
    for yrow in yearly:
        rows = char_by_year.get(int(yrow["year"]), [])
        for k in ("float_market_cap", "market_cap", "float_ratio", "listing_age", "amount_mean_20"):
            vals = [r[k] for r in rows if k in r]
            yrow[f"median_{k}"] = float(np.median(vals)) if vals else None

    phases = []
    for ph in e2.get("phases") or []:
        s, e = parse_date(ph["start"]), parse_date(ph["end"])
        sub = daily.filter((pl.col("date") >= s) & (pl.col("date") <= e))
        if sub.height < 2:
            continue
        idx_s = int(np.searchsorted(np.asarray(dates), s, side="left"))
        prev_nav = float(nav[idx_s - 1]) if idx_s > 0 else float(sub["nav"][0])
        nv = sub["nav"].to_numpy().astype(np.float64)
        rr = sub["ret"].to_numpy().astype(np.float64)
        peak = np.maximum.accumulate(np.concatenate(([prev_nav], nv)))[1:]
        ann = float((nv[-1] / prev_nav) ** (252.0 / max(len(nv), 1)) - 1.0) if prev_nav > 0 else None
        vol = float(np.std(rr, ddof=1) * np.sqrt(252.0)) if len(rr) > 1 else None
        phases.append(
            {
                "name": ph["name"],
                "start": str(s),
                "end": str(e),
                "cumulative_return": float(nv[-1] / prev_nav - 1.0) if prev_nav > 0 else None,
                "annualized_return": ann,
                "annualized_volatility": vol,
                "sharpe": float(ann / vol) if ann is not None and vol else None,
                "max_drawdown": float(np.min(nv / peak - 1.0)),
            }
        )

    # 2024 early-year extreme period daily analysis
    ep = e2.get("extreme_period") or {"start": "2024-01-02", "end": "2024-02-07"}
    ps, pe = parse_date(ep["start"]), parse_date(ep["end"])
    p_daily = daily.filter((pl.col("date") >= ps) & (pl.col("date") <= pe))
    p_pos = positions.filter((pl.col("date") >= ps) & (pl.col("date") <= pe))
    held_syms = sorted(set(p_pos["symbol"].unique().to_list()))
    bars = store.read_dataset("stock_bars", symbols=held_syms, start=ps, end=pe) if held_syms else pl.DataFrame()
    if bars.height == 0 and store.has_rows("stock_bars"):
        bars = pl.DataFrame()
    prev_close: dict[str, float] = {}
    # need prior close for first day returns
    pre_start = ps - dt.timedelta(days=10)
    bars_pre = store.read_dataset("stock_bars", symbols=held_syms, start=pre_start, end=pe) if held_syms else pl.DataFrame()
    bar_ret: dict[tuple[str, dt.date], float] = {}
    if bars_pre.height:
        b = bars_pre.sort(["symbol", "date"]).with_columns(
            (pl.col("close") / pl.col("close").shift(1).over("symbol") - 1.0).alias("ret")
        )
        for r in b.select(["symbol", "date", "ret"]).drop_nulls().to_dicts():
            bar_ret[(str(r["symbol"]), r["date"])] = float(r["ret"])
        _ = prev_close
    boards = dict(store.read_dataset("stock_list").select(["symbol", "board"]).iter_rows())
    day_rows: list[dict[str, Any]] = []
    for drow in p_daily.to_dicts():
        d = drow["date"]
        di = panel.date_row(d)
        pos_d = p_pos.filter(pl.col("date") == d)
        rets_day = []
        limit_down = 0
        suspended = 0
        for pr in pos_d.select(["symbol", "close", "market_value", "shares"]).to_dicts():
            sym = str(pr["symbol"])
            if d not in set(bars_pre.filter(pl.col("symbol") == sym)["date"].to_list()) if bars_pre.height else True:
                suspended += 1
            r = bar_ret.get((sym, d))
            if r is not None:
                rets_day.append(r)
                bd = str(boards.get(sym, "main"))
                thr = -0.195 if bd in ("chinext", "star") else -0.095
                if r <= thr:
                    limit_down += 1
        # exit time at 10% ADV20 participation
        exit_days = []
        if di is not None:
            amt = factors["amount_mean_20"][di]
            for pr in pos_d.select(["symbol", "market_value"]).to_dicts():
                c = scol.get(str(pr["symbol"]))
                if c is None or not np.isfinite(amt[c]) or amt[c] <= 0:
                    continue
                cap = 0.10 * float(amt[c])
                exit_days.append(float(pr["market_value"]) / cap if cap > 0 else None)
        day_rows.append(
            {
                "date": str(d),
                "nav": float(drow["nav"]),
                "daily_pnl": float(nav[dates.index(d)] - nav[dates.index(d) - 1]) if dates.index(d) > 0 else None,
                "daily_return": float(drow["ret"]),
                "n_positions": int(drow["n_positions"]),
                "holdings": pos_d["symbol"].to_list(),
                "cash": float(drow["cash"]),
                "cash_weight": float(drow["cash_weight"]),
                "position_weight": float(drow["position_weight"]),
                "mean_stock_return": float(np.mean(rets_day)) if rets_day else None,
                "n_holdings_down": int(sum(1 for x in rets_day if x < 0)),
                "n_limit_down_approx": int(limit_down),
                "n_suspended_by_missing_bar": int(suspended),
                "median_exit_days_at_10pct_adv20": float(np.median([x for x in exit_days if x is not None]))
                if any(x is not None for x in exit_days)
                else None,
                "max_exit_days_at_10pct_adv20": float(np.max([x for x in exit_days if x is not None]))
                if any(x is not None for x in exit_days)
                else None,
            }
        )
    rej_p = rejected.filter((pl.col("date") >= ps) & (pl.col("date") <= pe)) if rejected.height else rejected
    ord_p = orders.filter((pl.col("date") >= ps) & (pl.col("date") <= pe)) if orders.height else orders
    tr_p = trades.filter((pl.col("date") >= ps) & (pl.col("date") <= pe)) if trades.height else trades
    idx_ps = int(np.searchsorted(np.asarray(dates), ps, side="left"))
    prev_nav_ps = (
        float(nav[idx_ps - 1]) if idx_ps > 0 else (float(p_daily["nav"][0]) if p_daily.height else None)
    )
    crisis = {
        "period": {"start": str(ps), "end": str(pe)},
        "return": (
            float(p_daily["nav"][-1] / prev_nav_ps - 1.0)
            if p_daily.height and prev_nav_ps is not None and prev_nav_ps > 0
            else None
        ),
        "start_nav": float(prev_nav_ps) if prev_nav_ps is not None else None,
        "end_nav": float(p_daily["nav"][-1]) if p_daily.height else None,
        "min_daily_return": float(p_daily["ret"].min()) if p_daily.height else None,
        "daily_rows": day_rows,
        "orders_in_period": int(ord_p.height),
        "trades_in_period": int(tr_p.height),
        "rejected_orders_in_period": int(rej_p.height) if rej_p.height else 0,
        "rejection_reasons_in_period": {
            str(r["reason"]): int(r["count"])
            for r in (rej_p.group_by("reason").len().rename({"len": "count"}).to_dicts() if rej_p.height else [])
        },
        "actual_fill_rate_orders": float(tr_p.height / ord_p.height) if ord_p.height else None,
        "note": "Daily stock decline/limit-down approximate using raw close-to-close returns and board thresholds (10% main, 20% ChiNext/STAR); suspended counted when the symbol has no bar that day. Theoretical limit model, no historical limit prices. Period return/max-drawdown include the first in-window trading day return from the prior close (start_nav = prior close).",
    }

    # stress tests
    stress_cfg_tasks = []
    for mult, bps in (("slippage_x2", 10.0), ("slippage_x5", 25.0)):
        cfg = _c_base(exp, slippage_bps=bps)
        stress_cfg_tasks.append(_task(f"p33_exp6_{mult}", cfg, tags={"stress": mult}))
    for pct, part in (("liquidity_minus50", 0.05), ("liquidity_minus80", 0.02)):
        cfg = _c_base(exp, fill_model="adv20_amount_cap", max_participation=part, slippage_bps=5.0)
        stress_cfg_tasks.append(_task(f"p33_exp6_{pct}", cfg, tags={"stress": pct}))
    _run_tasks(store, exp, "exp6_stress", stress_cfg_tasks, force=force, spec_extra="stress_v1", job_prefix="exp6_stress")
    srecs = _collect_records(store, exp, "exp6_stress")
    stress_rows = []
    for rec in srecs:
        rid = str(rec["run_id"]).replace("p33_exp6_", "")
        row = _row_from_record(rec, {"scenario": rid, "kind": "engine_scenario"})
        stress_rows.append(row)
    # forced no-sell post-hoc overlay
    stress_n = [int(x) for x in ((e2.get("stress") or {}).get("forced_no_sell_days") or [3, 5, 10])]
    no_sell = _forced_no_sell_stress(daily, trades, bars_pre, stress_n)
    stress_rows.extend(no_sell)

    payload = {
        "schema": "phase3_3_exp6_yearly_extreme_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "yearly": yearly,
        "phases": phases,
        "extreme_period_2024": crisis,
        "stress": stress_rows,
        "notes": [
            "Observed history = engine backtest metrics/daily paths; artificial stress scenarios are labelled (engine_scenario vs posthoc_overlay) and are model-conditional.",
            "Liquidity -50%/-80% is modelled as an ADV20 participation cap of 5%/2% (half/one-fifth of the 10% baseline cap), not a measurement of real liquidity.",
            "Forced no-sell stress is a post-hoc overlay on observed SELL trades; it is not an engine accounting replay.",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp6_yearly.json", _clean(payload))
    _write_parquet(out / "exp6_yearly.parquet", yearly)
    _write_parquet(out / "exp6_phases.parquet", phases)
    _write_parquet(out / "exp6_2024_daily.parquet", day_rows)
    _write_parquet(out / "exp6_stress.parquet", [{k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in stress_rows])
    return _clean(payload)


# ================================================================== Exp 7
def _build_signal_dates_override(
    panel: Any,
    *,
    base_factor: str,
    mask: np.ndarray,
) -> pl.DataFrame:
    """Build a weekly-signal-date factor override panel with masked rows omitted."""
    scol = _symbol_col_map(panel)
    syms = np.array(panel.symbols)
    base = _factor(panel, base_factor)
    sig_rows = []
    for _exec_d, sig_d in weekly_rebalance_pairs(panel, panel.start_date, panel.end_date):
        r = panel.date_row(sig_d)
        if r is None:
            continue
        ok = np.isfinite(base[r]) & ~mask[r]
        cols = np.flatnonzero(ok)
        if len(cols) == 0:
            continue
        sig_rows.append(
            pl.DataFrame(
                {
                    "symbol": syms[cols],
                    "date": [sig_d] * len(cols),
                    "factor_value": base[r, cols].astype(np.float64),
                }
            )
        )
    _ = scol
    if not sig_rows:
        return pl.DataFrame(schema={"symbol": pl.String, "date": pl.Date, "factor_value": pl.Float64})
    return pl.concat(sig_rows).sort(["date", "symbol"])


def run_exp7(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e7 = exp.get("exp7") or {}
    controls = e7.get("controls") or {}
    tasks: list[BatchTask] = []
    desc: dict[str, Any] = {}
    # derive share-quality symbol subsets from audit output if available
    audit_dir = Path(store.settings.artifacts_dir) / "research" / "phase3_3" / "audit"
    qual_path = audit_dir / "symbol_quality.parquet"
    if not qual_path.exists():
        raise QuantlabError(
            "exp7 controls M/N require the Phase 3.3 share-quality table "
            f"({qual_path}); run `quantlab phase33 run --groups audit` "
            "(or `python scripts/run_phase3_3_audit.py run`) first"
        )
    qual = pl.read_parquet(qual_path)
    if qual.height == 0:
        raise QuantlabError(f"exp7 share-quality table is empty: {qual_path}")
    rel_syms: tuple[str, ...] = ()
    ver_syms: tuple[str, ...] = ()
    rel_df = qual.filter((pl.col("quality_label") != "unknown") & pl.col("has_daily_float") & ~pl.col("is_estimated_total_shares"))
    ver_df = qual.filter(pl.col("quality_label") == "verified")
    rel_syms = tuple(sorted(rel_df["symbol"].to_list()))
    ver_syms = tuple(sorted(ver_df["symbol"].to_list()))
    if not rel_syms or not ver_syms:
        raise QuantlabError(
            "exp7 M/N share-quality filter produced an empty symbol set; refusing to run the unfiltered universe"
        )
    need_override = False
    for cid in sorted(controls):
        cfg_over: dict[str, Any] = {}
        if cid == "A":
            # baseline A is taken from the exp0 C artifact; do not duplicate it
            continue
        if cid == "B":
            cfg_over.update(st_data_source="merged")
        elif cid == "C":
            cfg_over.update(st_data_source="merged", filter_exclude_st_unknown=True)
        elif cid == "D":
            cfg_over.update(filter_exclude_recent_gap_days=20)
        elif cid == "E":
            cfg_over.update(filter_exclude_recent_resume_gap=5, filter_exclude_recent_resume_lookback=20)
        elif cid == "F":
            cfg_over.update(filter_exclude_price_below=2.0)
        elif cid == "G":
            cfg_over.update(filter_exclude_price_below=5.0)
        elif cid == "H":
            cfg_over.update(filter_exclude_reversal_top_pct=5.0)
        elif cid == "I":
            cfg_over.update(filter_exclude_high_volatility_pct=5.0)
        elif cid == "J":
            cfg_over.update(min_listing_days=500)
        elif cid == "K":
            cfg_over.update(min_listing_days=750)
        elif cid == "L":
            need_override = True
            continue
        elif cid == "M":
            cfg_over.update(universe_symbols=rel_syms)
        elif cid == "N":
            cfg_over.update(universe_symbols=ver_syms)
        else:
            continue
        cfg = _c_base(exp, **cfg_over)
        rid = f"p33_exp7_{cid}"
        tasks.append(_task(rid, cfg, tags={"control": cid}))
        desc[rid] = {"control": cid, "description": controls[cid]}
    if need_override:
        panel = load_panel(store, exp, progress=progress)
        sc60 = _factor(panel, "share_change_60d")
        mask = np.isfinite(sc60) & (np.abs(sc60) >= 0.20)
        ov = _build_signal_dates_override(panel, base_factor="float_market_cap", mask=mask)
        cfg = _c_base(exp)
        rid = "p33_exp7_L"
        tasks.append(_task(rid, cfg, tags={"control": "L"}, override_panel=ov, override_id="exclude_share_anom_60d_ge20pct"))
        desc[rid] = {"control": "L", "description": controls["L"], "override_rows": int(ov.height)}
        _write_parquet(out / "exp7_L_share_change_60d_panel.parquet", ov)
    for hc in e7.get("delist_haircuts") or [0.0, 0.25, 0.5, 0.75, 1.0]:
        if float(hc) == 0.0:
            continue
        cfg = _c_base(exp, delisted_haircut=float(hc))
        rid = f"p33_exp7_haircut_{int(round(float(hc) * 100))}"
        tasks.append(_task(rid, cfg, tags={"haircut": float(hc)}))
        desc[rid] = {"control": f"haircut_{hc}", "delist_haircut": float(hc)}
    _, job_name = _run_tasks(
        store, exp, "exp7_risk_filters", tasks, force=force, shard=shard,
        spec_extra="controls_v1", job_prefix="exp7_risk_filters", progress_every=5,
    )
    if shard is not None:
        return {"controls": []}
    recs = _collect_records(store, exp, "exp7_risk_filters")
    rows = []
    # baseline row from exp0
    e0 = _ensure_exp0(store, exp)
    base_row = {
        "run_id": e0["strategies"]["C"]["run_id"],
        "control": "A",
        "description": controls.get("A", "original"),
        "cumulative_return": e0["strategies"]["C"]["metrics"].get("cumulative_return"),
        "annualized_return": e0["strategies"]["C"]["metrics"].get("annualized_return"),
        "sharpe": e0["strategies"]["C"]["metrics"].get("sharpe"),
        "max_drawdown": e0["strategies"]["C"]["metrics"].get("max_drawdown"),
        "turnover_annualized": e0["strategies"]["C"]["metrics"].get("turnover_annualized"),
        "total_costs": e0["strategies"]["C"]["metrics"].get("total_costs"),
        "avg_position_count": e0["strategies"]["C"]["metrics"].get("avg_position_count"),
        "avg_cash_weight": e0["strategies"]["C"]["metrics"].get("avg_cash_weight"),
    }
    rows.append(base_row)
    for rec in recs:
        rid = str(rec["run_id"])
        if rid not in desc:
            continue  # ignore legacy task records not in the current plan (e.g. old control A)
        info = rec.get("info") or {}
        ca = info.get("corporate_actions") or {}
        row = _row_from_record(rec, desc.get(rid, {}))
        row["delisting_settlements"] = ca.get("strategy_delisted_settlements") or info.get("delisted_settlement") or ca.get("delisted_settlements")
        row["execution_capacity"] = info.get("execution_capacity")
        rows.append(row)
    rows.sort(key=lambda r: str(r.get("control", "")))
    # held-stock risk profile for baseline using daily positions × panel masks
    panel = load_panel(store, exp, progress=progress)
    scol = _symbol_col_map(panel)
    art = _exp0_art(store, exp, "C")
    pos = pl.read_parquet(art / "positions.parquet").select(["date", "symbol"])
    st_bao_known = panel.st_known_bao
    n_held = 0
    n_st_true = 0
    n_st_unknown = 0
    n_suspended = 0
    for rec in pos.to_dicts():
        di = panel.date_row(rec["date"])
        c = scol.get(str(rec["symbol"]))
        if di is None or c is None:
            continue
        n_held += 1
        if panel.st_bao[di, c]:
            n_st_true += 1
        if not st_bao_known[c]:
            n_st_unknown += 1
        if not panel.valid[di, c]:
            n_suspended += 1
    held_profile = {
        "held_position_days": int(n_held),
        "bao_st_true_ratio": float(n_st_true / max(n_held, 1)),
        "bao_st_unknown_ratio": float(n_st_unknown / max(n_held, 1)),
        "suspended_or_missing_ratio": float(n_suspended / max(n_held, 1)),
        "note": "Held-day exposure from exp0 C daily positions joined with PIT BaoStock ST coverage (unknown != non-ST).",
    }
    payload = {
        "schema": "phase3_3_exp7_risk_filters_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "controls": rows,
        "baseline_held_profile": held_profile,
        "quality_filter_symbol_counts": {"M_reliable_source": len(rel_syms), "N_independently_verified": len(ver_syms)},
        "notes": [
            "One-variable-at-a-time filters on the C baseline; PIT filters only (signal-date close, trailing bars, trailing reversal/volatility, ST intervals, listing age, 60d share change).",
            "M/N restrict the universe using data-source reliability/independent-validation coverage, not returns; they are data-quality sensitivity experiments, not tradable strategies (coverage is defined with full-sample data).",
            "Under the current coverage-based label definition M and N select the identical verified set (verified is the only non-estimated label carrying a daily float series); both rows are retained because M is defined by source reliability and N by independent validation thresholds.",
            "L excludes names with a 60-trading-observation float-share change >= 20% as-of signal date (factor share_change_60d), computed PIT.",
            "Delisting haircut stress settles held delisted stocks at last close × (1 − haircut).",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp7_risk.json", _clean(payload))
    _write_parquet(out / "exp7_controls.parquet", [{k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in rows])
    return _clean(payload)


# ================================================================== Exp 8
def _exec_info(rec: dict[str, Any]) -> dict[str, Any]:
    info = rec.get("info") or {}
    ec = info.get("execution_capacity") or {}
    em = info.get("execution_model") or {}
    ex = info.get("execution") or {}
    return {
        "fill_rate_shares": ex.get("fill_rate_shares") or ex.get("fill_rate"),
        "partial_fill_rate": ex.get("partial_fill_rate"),
        "reject_rate": ex.get("reject_rate") or ec.get("rejected_order_ratio"),
        "rejected_order_count": info.get("rejected_order_count") or ec.get("rejected_order_count"),
        "liquidity_reduced_orders": ec.get("liquidity_reduced_orders"),
        "liquidity_rejected_orders": ec.get("liquidity_rejected_orders"),
        "cash_constrained_orders": ec.get("cash_constrained_orders"),
        "min_commission_extra_cost": ec.get("min_commission_extra_cost"),
        "lot_rounding_gap_ratio": ec.get("lot_rounding_gap_ratio"),
        "avg_order_adv": em.get("avg_order_to_adv20") or ex.get("avg_order_adv20"),
        "impact_cost_total": em.get("impact_cost_total") or ex.get("impact_cost_total"),
        "expired_residual_orders": em.get("expired_residual_orders"),
        "avg_exec_lag_days": em.get("avg_exec_lag_days"),
    }


def run_exp8(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e8 = exp.get("exp8") or {}
    tasks: list[BatchTask] = []
    desc: dict[str, Any] = {}
    bps_list = [float(x) for x in (e8.get("slippage_bps") or [0, 5, 10, 20, 30, 50, 80, 100, 150, 200])]
    for bps in bps_list:
        cfg = _c_base(exp, slippage_bps=bps)
        rid = f"p33_exp8_slip_{int(bps)}"
        tasks.append(_task(rid, cfg, tags={"model": "M2_fixed_slippage", "slippage_bps": bps}))
        desc[rid] = {"model": "M2_fixed_slippage", "slippage_bps": bps}
    for bps in [float(x) for x in (e8.get("breakeven_extra_bps") or [300, 500, 800, 1200, 2000])]:
        cfg = _c_base(exp, slippage_bps=bps)
        rid = f"p33_exp8_slip_{int(bps)}"
        if rid not in desc:
            tasks.append(_task(rid, cfg, tags={"model": "M2_breakeven_extra", "slippage_bps": bps}))
            desc[rid] = {"model": "M2_breakeven_extra", "slippage_bps": bps}
    for p in [float(x) for x in (e8.get("participation") or [0.001, 0.005, 0.01, 0.02, 0.05, 0.10])]:
        cfg = _c_base(exp, fill_model="adv20_amount_cap", max_participation=p)
        rid = f"p33_exp8_adv_{str(p).replace('.', 'p')}"
        tasks.append(_task(rid, cfg, tags={"model": "M3_adv20_cap", "max_participation": p}))
        desc[rid] = {"model": "M3_adv20_cap", "max_participation": p}
    for y in [float(x) for x in (e8.get("impact_y") or [0.0, 0.1, 0.25, 0.5, 1.0, 2.0])]:
        if y == 0.0:
            continue
        cfg = _c_base(exp, impact_model="sqrt", impact_y=y)
        rid = f"p33_exp8_impact_{str(y).replace('.', 'p')}"
        tasks.append(_task(rid, cfg, tags={"model": "M4_sqrt_impact", "impact_y": y}))
        desc[rid] = {"model": "M4_sqrt_impact", "impact_y": y}
    # conservative open variants
    for tag, extra in (
        ("conservative_open", {"conservative_open": True}),
        ("conservative_open_adv10", {"conservative_open": True, "fill_model": "adv20_amount_cap", "max_participation": 0.10}),
    ):
        cfg = _c_base(exp, **extra)
        rid = f"p33_exp8_{tag}"
        tasks.append(_task(rid, cfg, tags={"model": "M5_conservative_open"}))
        desc[rid] = {"model": "M5_conservative_open", "variant": tag}
    for sch in e8.get("schedules") or ["delay_1", "delay_2", "split_2", "split_3", "split_5"]:
        cfg = _c_base(exp, execution_schedule=str(sch))
        rid = f"p33_exp8_sched_{sch}"
        tasks.append(_task(rid, cfg, tags={"model": "M6_delay_split", "schedule": sch}))
        desc[rid] = {"model": "M6_delay_split", "schedule": sch}
    _, job_name = _run_tasks(
        store, exp, "exp8_execution", tasks, force=force, shard=shard,
        spec_extra="exec_v1", job_prefix="exp8_execution", progress_every=5,
    )
    if shard is not None:
        return {"rows": []}
    recs = _collect_records(store, exp, "exp8_execution")
    rows = []
    for rec in recs:
        rid = str(rec["run_id"])
        d = desc.get(rid, {})
        row = _row_from_record(rec, d)
        row.update(_exec_info(rec))
        rows.append(row)
    rows.sort(key=lambda r: (str(r.get("model")), str(r.get("slippage_bps", "")), str(r.get("max_participation", "")), str(r.get("schedule", ""))))
    # regression / breakeven interpolation on fixed-slippage curve
    slip_rows = sorted(
        [r for r in rows if r.get("model", "").startswith("M2") and r.get("cumulative_return") is not None],
        key=lambda r: float(r["slippage_bps"]),
    )
    breakeven = {"cumulative_return_zero_bps": None, "annualized_return_zero_bps": None}
    for metric, key in (("cumulative_return", "cumulative_return_zero_bps"), ("annualized_return", "annualized_return_zero_bps")):
        for a, b in zip(slip_rows[:-1], slip_rows[1:], strict=False):
            ya, yb = float(a[metric]), float(b[metric])
            if (ya > 0 >= yb) or (ya < 0 <= yb):
                xa, xb = float(a["slippage_bps"]), float(b["slippage_bps"])
                if yb != ya:
                    breakeven[key] = xa + (0 - ya) * (xb - xa) / (yb - ya)
                    breakeven[f"{metric}_bracket_bps"] = [xa, xb]
                break
    # scenarios notes
    payload = {
        "schema": "phase3_3_exp8_execution_realism_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "rows": rows,
        "breakeven": breakeven,
        "scenarios": desc,
        "notes": [
            "M1 baseline is exp0 C (open_full, 5 bps adverse slippage, 1M CNY).",
            "M2 fixed adverse slippage per side on top of commission/stamp/transfer fees.",
            "M3 ADV20 participation cap uses trailing 20-day average amount strictly before the open; missing days count as zero turnover (conservative). Residual orders are tracked in info.",
            "M4 sqrt impact = Y * sigma20 * sqrt(order_value / ADV20): STRESS-TEST ASSUMPTION, not calibrated.",
            "M5 conservative_open: never treat full-day volume as open-auction capacity; buys at theoretical limit-up / sells at limit-down unfillable; no opening-auction volume data exists.",
            "M6 delay_1/delay_2 execute the rebalance plan at the open 1/2 trading days later; split_2/3/5 split targets into daily tranches; later signals supersede unfinished tranches.",
            "Checks: no future volume is used (ADV20/sigma strictly trailing); theoretical limit checks at the open; unfilled residuals tracked/rejected; capital cannot be double-spent; exit uses the actual open/close of the execution day (no look-back).",
            "Without real opening-auction/tick data, these are model-conditional stress tests, not realized execution results.",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp8_execution.json", _clean(payload))
    _write_parquet(out / "exp8_execution.parquet", [{k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in rows])
    return _clean(payload)


# ================================================================== Exp 9
def run_exp9(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e9 = exp.get("exp9") or {}
    capitals = [float(x) for x in (e9.get("capitals") or [50000, 100000, 200000, 300000, 500000, 1000000, 2000000, 5000000, 10000000, 30000000, 50000000, 100000000, 500000000])]
    positions = [int(x) for x in (e9.get("positions") or [5, 10, 20, 30, 50, 100])]
    tasks: list[BatchTask] = []
    desc: dict[str, Any] = {}

    def _add(cap: float, pos: int, scenario: str, **ov: Any) -> None:
        cfg = _c_base(
            exp, initial_capital=float(cap), top_n=int(pos),
            fill_model=str(ov.pop("fill_model", "adv20_amount_cap")),
            max_participation=float(ov.pop("max_participation", 0.10)),
            slippage_bps=float(ov.pop("slippage_bps", 5.0)),
            **ov,
        )
        rid = f"p33_exp9_{int(cap)}_{pos}_{scenario}"
        tasks.append(_task(rid, cfg, tags={"capital": cap, "positions": pos, "scenario": scenario}))
        desc[rid] = {"capital": cap, "positions": pos, "scenario": scenario}

    for cap in capitals:
        for pos in positions:
            _add(cap, pos, "adv10_slip5")
    for cap in capitals:
        _add(cap, 30, "adv1_slip5", max_participation=0.01)
        _add(cap, 30, "adv10_slip20", slippage_bps=20.0)
        _add(cap, 30, "adv10_impactY025", impact_model="sqrt", impact_y=0.25)
    _, job_name = _run_tasks(
        store, exp, "exp9_capacity", tasks, force=force, shard=shard,
        spec_extra="capacity_v1", job_prefix="exp9_capacity", progress_every=10,
    )
    if shard is not None:
        return {"rows": []}
    recs = _collect_records(store, exp, "exp9_capacity")
    rows = []
    for rec in recs:
        rid = str(rec["run_id"])
        row = _row_from_record(rec, desc.get(rid, {}))
        row.update(_exec_info(rec))
        rows.append(row)
    rows.sort(key=lambda r: (r.get("scenario", ""), float(r.get("capital", 0)), int(r.get("positions", 0))))
    # 2D heatmaps for default scenario
    heatmaps: dict[str, Any] = {}
    for metric in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown", "final_nav"):
        mat = []
        for cap in capitals:
            row = []
            for pos in positions:
                hit = next((r for r in rows if r.get("scenario") == "adv10_slip5" and float(r.get("capital", 0)) == cap and int(r.get("positions", 0)) == pos), None)
                row.append(hit.get(metric) if hit else None)
            mat.append(row)
        heatmaps[metric] = {"capitals": capitals, "positions": positions, "matrix": mat}
    payload = {
        "schema": "phase3_3_exp9_capital_scale_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "rows": rows,
        "heatmaps": heatmaps,
        "notes": [
            "All capacity results are model-conditional stress estimates, not real capacity. Initial capital is applied to the full strategy NAV; idle cash stays in the return denominator.",
            "Default scenario: ADV20 participation cap 10%, 5 bps adverse slippage, commission 3 bp min 5 CNY, board lots, T+1.",
            "At small capital, lot rounding, minimum commission and price/lot indivisibility can leave cash idle and reduce actual holdings below the target; idle cash is NOT a risk-control benefit.",
            "Institutional comparison sizes (30M-500M) are model scenarios only; ADV caps bind strongly and fill rates fall.",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp9_capacity.json", _clean(payload))
    _write_parquet(out / "exp9_capacity.parquet", [{k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in rows])
    return _clean(payload)


# ================================================================== Exp 10
def run_exp10(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e10 = exp.get("exp10") or {}
    positions = [int(x) for x in (e10.get("positions") or [10, 20, 30, 50, 100, 200, 300])]
    freqs = list(e10.get("frequencies") or ["daily", "weekly", "biweekly", "monthly", "quarterly", "semiannual", "annual"])
    tasks: list[BatchTask] = []
    desc: dict[str, Any] = {}

    def _add(rid: str, tag: dict[str, Any], **ov: Any) -> None:
        cfg = _c_base(exp, **ov)
        tasks.append(_task(rid, cfg, tags=tag))
        desc[rid] = dict(tag)

    for f in freqs:
        for pos in positions:
            _add(f"p33_exp10_grid_{f}_{pos}", {"kind": "grid", "frequency": f, "positions": pos}, rebalance=f, top_n=pos)
    for off in e10.get("weekly_offsets") or [0, 1, 2, 3, 4]:
        _add(f"p33_exp10_woff_{off}", {"kind": "weekly_offset", "offset": int(off)}, rebalance="weekly", top_n=30, rebalance_day_offset=int(off))
    for anc in e10.get("monthly_offsets") or ["first", "middle", "last"]:
        if anc == "first":
            continue
        _add(f"p33_exp10_manc_{anc}", {"kind": "monthly_anchor", "anchor": anc}, rebalance="monthly", top_n=30, rebalance_anchor=str(anc))
    for months in ((2, 5, 8, 11), (3, 6, 9, 12)):
        _add(
            f"p33_exp10_qmonths_{months[0]}", {"kind": "quarterly_phase", "months": list(months)},
            rebalance="quarterly", top_n=30, rebalance_months=months,
        )
    _add("p33_exp10_semiannual_phase2", {"kind": "semiannual_phase", "months": [2, 8]}, rebalance="semiannual", top_n=30, rebalance_months=(2, 8))
    for mult in e10.get("buffers") or [2]:
        _add(f"p33_exp10_buffer_{mult}x", {"kind": "buffer", "multiplier": int(mult)}, rebalance="weekly", top_n=30, buffer_exit_rank=30 * int(mult))
    for mh in e10.get("min_hold_days") or [20, 60]:
        _add(f"p33_exp10_minhold_{mh}", {"kind": "min_hold", "days": int(mh)}, rebalance="weekly", top_n=30, min_hold_days=int(mh))
    for tc in e10.get("turnover_caps") or [0.10, 0.25]:
        _add(f"p33_exp10_turnovercap_{int(float(tc) * 100)}", {"kind": "turnover_cap", "cap": float(tc)}, rebalance="weekly", top_n=30, max_turnover_per_rebalance=float(tc))
    _, job_name = _run_tasks(
        store, exp, "exp10_grid", tasks, force=force, shard=shard,
        spec_extra="grid_v1", job_prefix="exp10_grid", progress_every=10,
    )
    if shard is not None:
        return {"rows": []}
    recs = _collect_records(store, exp, "exp10_grid")
    rows = []
    for rec in recs:
        rid = str(rec["run_id"])
        row = _row_from_record(rec, desc.get(rid, {}))
        row.update(_exec_info(rec))
        rows.append(row)
    rows.sort(key=lambda r: (str(r.get("kind")), str(r.get("frequency", "")), int(r.get("positions", 0) or 0), str(r.get("run_id"))))
    payload = {
        "schema": "phase3_3_exp10_frequency_buffer_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "rows": rows,
        "notes": [
            "Full pre-declared grid retained, including losing/unstable cells; no historical-best selection is declared final.",
            "weekly_offsets shift the weekly execution date forward 0..4 trading days within the same ISO week; signal date is always the previous trading day.",
            "monthly_anchor first/middle/last: first trading day, trading day closest to the 15th, last trading day of each month.",
            "quarterly_phase tests (Jan/Apr/Jul/Oct) default, (Feb/May/Aug/Nov) and (Mar/Jun/Sep/Dec) on the first trading day of those months.",
            "buffer_exit_rank=60 keeps existing holdings while rank <= 60 (enter top 30); min_hold_days protects holdings; max_turnover scales one-way turnover per rebalance.",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp10_grid.json", _clean(payload))
    _write_parquet(out / "exp10_grid.parquet", [{k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in rows])
    return _clean(payload)


# ================================================================== Exp 11
def _weekly_override(panel: Any, values: np.ndarray, mask: np.ndarray | None = None) -> pl.DataFrame:
    """Override panel for weekly signal dates from a dense [n_days, n_syms] matrix."""
    syms = np.array(panel.symbols)
    frames = []
    for exec_d, sig_d in weekly_rebalance_pairs(panel, panel.start_date, panel.end_date):
        _ = exec_d
        r = panel.date_row(sig_d)
        if r is None:
            continue
        ok = np.isfinite(values[r])
        if mask is not None:
            ok = ok & ~mask[r]
        cols = np.flatnonzero(ok)
        if len(cols) == 0:
            continue
        frames.append(
            pl.DataFrame(
                {
                    "symbol": syms[cols],
                    "date": [sig_d] * len(cols),
                    "factor_value": values[r, cols].astype(np.float64),
                }
            )
        )
    if not frames:
        return pl.DataFrame(schema={"symbol": pl.String, "date": pl.Date, "factor_value": pl.Float64})
    return pl.concat(frames).sort(["date", "symbol"])


def run_exp11(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    from quantlab.experiments.low_liquidity_research import (
        _block_bootstrap_t,
        _huber_resid,
        _rank01,
        _standardize_cols,
    )
    out = exp_out(store, exp)
    panel = load_panel(store, exp, progress=progress)
    n_days = panel.n_days
    factor = _factor(panel, "log_float_market_cap")
    cap = _factor(panel, "log_market_cap")
    ratio = _factor(panel, "float_ratio")
    price = _factor(panel, "log_price")
    amt = _factor(panel, "amount_mean_20")
    log_amt = np.where(np.isfinite(amt) & (amt > 0), np.log(np.maximum(amt, 1e-12)), np.nan).astype(np.float32)
    vol = _factor(panel, "volatility_20")
    age = _factor(panel, "listing_age")
    # raw age is right-skewed; use log(age+1)
    log_age = np.where(np.isfinite(age) & (age >= 0), np.log(np.maximum(age, 0.0) + 1.0), np.nan).astype(np.float32)
    ind = panel.industry_code
    elig = panel.eligibility(st_source="legacy")
    fwd5 = execution_aware_forward_returns(panel, 5).astype(np.float64)
    fwd20 = execution_aware_forward_returns(panel, 20).astype(np.float64)
    start_row = int(bisect.bisect_left(panel.calendar, panel.start_date))
    end_row = int(bisect.bisect_right(panel.calendar, panel.end_date)) - 1
    sig_set = set()
    for _exec_d, sig_d in weekly_rebalance_pairs(panel, panel.start_date, panel.end_date):
        r = panel.date_row(sig_d)
        if r is not None:
            sig_set.add(int(r))
    variants: dict[str, list[str]] = {
        "raw": [],
        "total_cap_neutral": ["cap"],
        "industry_neutral": ["industry"],
        "listing_age_neutral": ["age"],
        "price_neutral": ["price"],
        "liquidity_neutral": ["liquidity"],
        "volatility_neutral": ["vol"],
        "total_cap_industry_neutral": ["cap", "industry"],
        "total_cap_industry_age_neutral": ["cap", "industry", "age"],
        "total_cap_industry_price_vol_amount_neutral": ["cap", "industry", "price", "vol", "liquidity"],
    }
    methods = ("ols", "rank_ols", "huber_irls")
    weekly_rows: dict[str, list[tuple[int, str, float]]] = {v: [] for v in variants}
    ic_rec5: dict[tuple[str, str], list[tuple[dt.date, float, float]]] = {}
    ic_rec20: dict[tuple[str, str], list[tuple[dt.date, float, float]]] = {}
    group_rec: dict[tuple[str, str], list[list[float]]] = {}
    ext_rec: dict[tuple[str, str], list[tuple[float, float]]] = {}
    fm_models = {
        "M1_raw": [],
        "M2_cap": ["cap"],
        "M3_cap_industry": ["cap", "industry"],
        "M4_cap_industry_age_price_vol_amount": ["cap", "industry", "age", "price", "vol", "liquidity"],
    }
    fm_rec: dict[tuple[str, str], list[list[float]]] = {}
    fm_r2: dict[tuple[str, str], list[float]] = {(m, t): [] for m in fm_models for t in ("level", "rank")}
    vif_acc: dict[str, list[float]] = {k: [] for k in ("cap", "price", "vol", "age", "liquidity")}
    cond_acc: dict[str, list[float]] = {v: [] for v in variants}
    rank_acc: dict[str, list[int]] = {v: [] for v in variants}
    corr_acc: list[np.ndarray] = []
    algebra_err: list[float] = []
    sample_res: dict[str, list[np.ndarray]] = {"ols": [], "rank_ols": [], "huber_irls": []}
    sampled_dates: set[int] = set()
    missing_frac: list[float] = []
    n_days_used = 0
    days_all = sorted(set(range(start_row, min(end_row + 1, n_days - 5))) | sig_set)
    for di in days_all:
        if di < 0 or di >= n_days:
            continue
        in_window = start_row <= di <= end_row
        base = (
            elig[di]
            & np.isfinite(factor[di])
            & np.isfinite(cap[di])
            & np.isfinite(price[di])
            & np.isfinite(vol[di])
            & np.isfinite(log_age[di])
            & np.isfinite(log_amt[di])
            & (ind[di] > 0)
        )
        cols = np.flatnonzero(base)
        if in_window:
            elig_n = int(elig[di].sum())
            missing_frac.append(1.0 - len(cols) / max(elig_n, 1))
        if len(cols) < 30:
            continue
        y = factor[di, cols].astype(np.float64)
        x_cap = cap[di, cols].astype(np.float64)
        x_price = price[di, cols].astype(np.float64)
        x_vol = vol[di, cols].astype(np.float64)
        x_age = log_age[di, cols].astype(np.float64)
        x_liq = log_amt[di, cols].astype(np.float64)
        x_ratio = ratio[di, cols].astype(np.float64)
        ok_algebra = np.isfinite(x_ratio) & (x_cap + np.log(np.maximum(x_ratio, 1e-12)) > -1e9)
        if ok_algebra.any():
            diff = np.abs(y[ok_algebra] - (x_cap[ok_algebra] + np.log(x_ratio[ok_algebra])))
            algebra_err.append(float(np.nanmax(diff)))
        codes = ind[di, cols]
        uniq = np.unique(codes)
        dummy = np.zeros((len(cols), len(uniq) - 1), dtype=np.float64)
        for j, c in enumerate(uniq[1:]):
            dummy[:, j] = (codes == c).astype(np.float64)
        ones = np.ones((len(cols), 1), dtype=np.float64)
        z = {
            "factor": _standardize_cols(y),
            "cap": _standardize_cols(x_cap),
            "price": _standardize_cols(x_price),
            "vol": _standardize_cols(x_vol),
            "age": _standardize_cols(x_age),
            "liquidity": _standardize_cols(x_liq),
        }
        rk = {
            "factor": _rank01(y).reshape(-1, 1),
            "cap": _rank01(x_cap).reshape(-1, 1),
            "price": _rank01(x_price).reshape(-1, 1),
            "vol": _rank01(x_vol).reshape(-1, 1),
            "age": _rank01(x_age).reshape(-1, 1),
            "liquidity": _rank01(x_liq).reshape(-1, 1),
        }
        # numeric scale for level regressions: use raw standardized values (not rank)
        f_rank = _rank01(y).reshape(-1, 1)
        # forward-return masks are day-scoped (shared by variant IC/groups and FM)
        ok5 = np.isfinite(fwd5[di, cols])
        ok20 = np.isfinite(fwd20[di, cols])
        y5 = fwd5[di, cols][ok5]
        y20 = fwd20[di, cols][ok20]
        if (di - start_row) % 10 == 0 and in_window:
            m = np.column_stack([z[k] for k in ("factor", "cap", "price", "vol", "age", "liquidity")])
            cm = np.corrcoef(m, rowvar=False)
            if np.isfinite(cm).all():
                corr_acc.append(cm)
            for k in ("cap", "price", "vol", "age", "liquidity"):
                others = [kk for kk in ("factor", "cap", "price", "vol", "age", "liquidity") if kk != k]
                Xo = np.column_stack([ones, np.column_stack([z[o] for o in others])])
                _, _, r2v = _ols_fit(z[k][:, 0], Xo)
                vif_acc[k].append(float(1.0 / max(1e-9, 1.0 - r2v)))
        # variant residuals
        for vname, exps in variants.items():
            parts_l = [ones]
            parts_r = [ones]
            for e in exps:
                if e == "industry":
                    parts_l.append(dummy)
                    parts_r.append(dummy)
                else:
                    parts_l.append(z[e])
                    parts_r.append(rk[e])
            X_l = np.hstack(parts_l)
            X_r = np.hstack(parts_r)
            if (di - start_row) % 10 == 0 and in_window:
                for X in (X_l, X_r):
                    try:
                        s = np.linalg.svd(X, compute_uv=False)
                        cond_acc[vname].append(float(s[0] / s[-1]) if s[-1] > 0 else float("inf"))
                        rank_acc[vname].append(int(np.linalg.matrix_rank(X)))
                    except Exception:  # noqa: BLE001
                        pass
            if vname == "raw":
                res_l = z["factor"][:, 0].copy()
                res_r = rk["factor"][:, 0].copy()
                res_h = z["factor"][:, 0].copy()
            else:
                _, res_l, _ = _ols_fit(z["factor"][:, 0], X_l)
                _, res_r, _ = _ols_fit(rk["factor"][:, 0], X_r)
                res_h = _huber_resid(z["factor"][:, 0], X_l)
            if di in sig_set:
                for j, c in enumerate(cols):
                    weekly_rows[vname].append((di, panel.symbols[int(c)], float(res_l[j])))
            if not in_window:
                continue
            # statistics for days with forward returns
            if ok5.sum() < 50:
                continue
            for meth, res in (("ols", res_l), ("rank_ols", res_r), ("huber_irls", res_h)):
                rr = res[ok5]
                if np.std(rr) <= 0 or np.std(y5) <= 0:
                    continue
                ic_rec5.setdefault((vname, meth), []).append(
                    (panel.calendar[di], float(np.corrcoef(rr, y5)[0, 1]), float(np.corrcoef(_rank01(rr), _rank01(y5))[0, 1]))
                )
                if meth in ("ols", "rank_ols") and ok20.sum() >= 50:
                    rr20 = res[ok20]
                    if np.std(rr20) > 0 and np.std(y20) > 0:
                        ic_rec20.setdefault((vname, meth), []).append(
                            (panel.calendar[di], float(np.corrcoef(rr20, y20)[0, 1]), float(np.corrcoef(_rank01(rr20), _rank01(y20))[0, 1]))
                        )
                if meth in ("ols", "rank_ols"):
                    order = np.argsort(res[ok5], kind="mergesort")
                    yv = y5
                    groups = np.array_split(order, 10)
                    group_rec.setdefault((vname, meth), []).append([float(np.mean(yv[g])) for g in groups])
                    n30 = min(30, len(order) // 10)
                    ext_rec.setdefault((vname, meth), []).append(
                        (float(np.mean(yv[order[-n30:]])), float(np.mean(yv[order[:n30]])))
                    )
                if di % 20 == 0:
                    sample_res.setdefault(meth, []).append(res[ok5].copy())
                    sampled_dates.add(int(di))
        # Fama-MacBeth regressions (factor slope with controls), once per day
        if not in_window or ok5.sum() < 50:
            continue
        for mname, exps in fm_models.items():
            for tr, fv, maps in (("level", z["factor"], z), ("rank", f_rank, rk)):
                # y5 is restricted to rows with a finite forward return; all
                # regressors must use the same ok5 mask.
                parts = [ones[ok5], fv[ok5]]
                for e in exps:
                    if e == "industry":
                        parts.append(dummy[ok5])
                    else:
                        parts.append(maps[e][ok5])
                X = np.hstack(parts)
                beta, _, r2 = _ols_fit(y5, X)
                fm_rec.setdefault((mname, tr), []).append([float(beta[1]), float(r2), float(X.shape[1])])
                fm_r2[(mname, tr)].append(float(r2))
        if in_window:
            n_days_used += 1
        if n_days_used % 200 == 0:
            (progress or (lambda _m: None))(f"exp11: {n_days_used} dates")

    def _ic_row(vname: str, meth: str, recs: list[tuple[dt.date, float, float]], horizon: int) -> dict[str, Any]:
        pears = np.array([r[1] for r in recs], dtype=np.float64)
        ranks = np.array([r[2] for r in recs], dtype=np.float64)
        nw_p = newey_west_tstat(pears, lag=max(horizon - 1, 0))
        nw_r = newey_west_tstat(ranks, lag=max(horizon - 1, 0))
        boot = _block_bootstrap_t(ranks, block=max(4 * horizon, 20), n_boot=300, seed=0)
        return {
            "variant": vname,
            "method": meth,
            "horizon_days": horizon,
            "n_dates": int(len(recs)),
            "ic_mean": float(np.mean(pears)),
            "ic_std": float(np.std(pears, ddof=1)),
            "icir": float(np.mean(pears) / np.std(pears, ddof=1)) if np.std(pears, ddof=1) > 0 else None,
            "rank_ic_mean": float(np.mean(ranks)),
            "rank_ic_std": float(np.std(ranks, ddof=1)),
            "rank_icir": float(np.mean(ranks) / np.std(ranks, ddof=1)) if np.std(ranks, ddof=1) > 0 else None,
            "ic_hac_t": nw_p["t"],
            "ic_hac_p": _p_from_t(nw_p["t"]),
            "rank_ic_hac_t": nw_r["t"],
            "rank_ic_hac_p": _p_from_t(nw_r["t"]),
            "rank_ic_block_bootstrap_t": boot.get("t"),
            "rank_ic_block_bootstrap_p": boot.get("p_two_sided"),
        }

    ic_rows = []
    for (vname, meth), recs in sorted(ic_rec5.items()):
        ic_rows.append(_ic_row(vname, meth, recs, 5))
    for (vname, meth), recs in sorted(ic_rec20.items()):
        ic_rows.append(_ic_row(vname, meth, recs, 20))
    def _bh_q(pvals: list[float]) -> list[float]:
        m = len(pvals)
        order = np.argsort(pvals, kind="mergesort")
        q = np.empty(m, dtype=np.float64)
        prev = 1.0
        for rank_i in range(m - 1, -1, -1):
            idx = int(order[rank_i])
            prev = min(prev, float(pvals[idx]) * m / (rank_i + 1))
            q[idx] = min(prev, 1.0)
        return [float(x) for x in q]

    def _attach_bh(rows: list[dict[str, Any]], p_field: str, q_field: str) -> None:
        ok = [i for i, r in enumerate(rows) if r.get(p_field) is not None]
        if not ok:
            return
        qs = _bh_q([float(rows[i][p_field]) for i in ok])
        for i, qv in zip(ok, qs, strict=True):
            rows[i][q_field] = qv

    for _pf, _qf in (("ic_hac_p", "ic_hac_q"), ("rank_ic_hac_p", "rank_ic_hac_q")):
        _attach_bh(ic_rows, _pf, _qf)
    group_rows = []
    for (vname, meth), gs in sorted(group_rec.items()):
        arr = np.asarray(gs, dtype=np.float64)
        for g in range(10):
            s = arr[:, g]
            nw = newey_west_tstat(s, lag=4)
            group_rows.append(
                {
                    "variant": vname, "method": meth, "group": g + 1,
                    "mean_5d_return": float(np.mean(s)),
                    "hac_t": nw["t"],
                    "annualized_approx": float((1.0 + np.mean(s)) ** (252.0 / 5.0) - 1.0),
                    "n_dates": int(len(s)),
                }
            )
    mono = {}
    for (vname, meth), gs in sorted(group_rec.items()):
        arr = np.asarray(gs, dtype=np.float64)
        means = arr.mean(axis=0)
        mono[f"{vname}|{meth}"] = float(np.corrcoef(np.arange(10), means)[0, 1]) if np.std(means) > 0 else None
    ext_rows = []
    for (vname, meth), xs in sorted(ext_rec.items()):
        arr = np.asarray(xs, dtype=np.float64)
        for label, idx in (("bottom30_lowest_residual", 1), ("top30_highest_residual", 0)):
            s = arr[:, idx]
            nw = newey_west_tstat(s, lag=4)
            ext_rows.append(
                {
                    "variant": vname, "method": meth, "tail": label,
                    "mean_5d_return": float(np.mean(s)),
                    "hac_t": nw["t"],
                    "hac_p": _p_from_t(nw["t"]),
                    "n_dates": int(len(s)),
                }
            )
    fm_rows = []
    for (mname, tr), recs in sorted(fm_rec.items()):
        arr = np.asarray(recs, dtype=np.float64)
        nw = newey_west_tstat(arr[:, 0], lag=4)
        fm_rows.append(
            {
                "model": mname, "transform": tr,
                "slope_mean": float(nw["mean"]),
                "hac_t": nw["t"],
                "hac_p": _p_from_t(nw["t"]),
                "mean_r2": float(np.mean(arr[:, 1])),
                "n_dates": int(len(arr)),
            }
        )
    _attach_bh(fm_rows, "hac_p", "hac_q")
    meta_cols = ["factor", "log_market_cap", "log_price", "volatility_20", "log_listing_age", "log_amount20"]
    collinearity = {
        "mean_correlation_matrix": (
            {"columns": meta_cols, "matrix": np.mean(np.stack(corr_acc), axis=0).tolist()} if corr_acc else None
        ),
        "mean_vif": {k: float(np.mean(v)) if v else None for k, v in vif_acc.items()},
        "design_condition_number_mean": {k: float(np.mean(v)) if v else None for k, v in cond_acc.items()},
        "design_rank_min": {k: int(min(v)) if v else None for k, v in rank_acc.items()},
        "algebraic_identity_max_abs_error": float(max(algebra_err)) if algebra_err else None,
        "algebraic_identity": "log(float_market_cap) = log(market_cap) + log(float_ratio) exactly (float/total from PIT shares); total-cap neutralisation therefore yields log(float_ratio) plus a constant. float_ratio is never included as an additional regressor alongside both log caps.",
        "missing_sample_bias": {
            "mean_share_of_eligible_excluded_due_to_missing_exposure_or_industry": float(np.mean(missing_frac)) if missing_frac else None,
            "p95": float(np.quantile(missing_frac, 0.95)) if missing_frac else None,
            "n_dates": int(len(missing_frac)),
            "note": "Regression sample requires finite factor, total cap, price, volatility, listing age, amount20 and CSRC industry (quarterly snapshot); excluded names may be systematically different (e.g. missing industry).",
        },
        "vif_note": "VIF of each standardized variable on the other five numeric variables (industry dummies excluded), averaged over sampled dates.",
    }
    resid_summary: dict[str, Any] = {
        "by_method": {},
        "n_distinct_dates_sampled": int(len(sampled_dates)),
        "sampling_scheme": "every 20th in-window date; each sampled residual vector is one variant cross-section (10 variants per date) for a method; n_sampled_arrays counts variant-vectors, not independent dates.",
        "note": "Residuals are sampled every 20th date on the ok5 cross-section; ols/huber_irls are standardized-level residuals and rank_ols is percentile-rank residuals, reported separately per method (never pooled across methods); all 10 variants and all 3 methods are included.",
    }
    for meth, lst in sample_res.items():
        if lst:
            allr = np.concatenate(lst)
            resid_summary["by_method"][meth] = {
                "pooled_sample_quantiles": {str(q): float(np.quantile(allr, q / 100.0)) for q in (1, 5, 25, 50, 75, 95, 99)},
                "mean": float(np.mean(allr)), "std": float(np.std(allr)),
                "n_sampled_arrays": int(len(lst)),
                "n_distinct_dates": int(len(sampled_dates)),
            }
    # write weekly residual panels for engine backtests
    res_dir = out / "exp11"
    res_dir.mkdir(parents=True, exist_ok=True)
    override_panels: dict[str, pl.DataFrame] = {}
    for vname, rows in weekly_rows.items():
        df = (
            pl.DataFrame(
                {
                    "symbol": [r[1] for r in rows],
                    "date": [panel.calendar[r[0]] for r in rows],
                    "factor_value": [r[2] for r in rows],
                },
                schema={"symbol": pl.String, "date": pl.Date, "factor_value": pl.Float64},
            )
            if rows
            else pl.DataFrame(schema={"symbol": pl.String, "date": pl.Date, "factor_value": pl.Float64})
        )
        override_panels[vname] = df
        _write_parquet(res_dir / f"residual_{vname}.parquet", df)
    # engine residual backtests
    tasks = []
    for vname in variants:
        cfg = _base(
            exp, strategy="single_factor_bottom", factor="log_float_market_cap", top_n=30,
        )
        tasks.append(
            _task(
                f"p33_exp11_engine_{vname}", cfg, tags={"variant": vname},
                override_panel=override_panels[vname], override_id=f"exp11_residual_{vname}",
            )
        )
    _, job_name = _run_tasks(
        store, exp, "exp11_engine", tasks, force=force, shard=shard,
        spec_extra="residual_v1", job_prefix="exp11_engine", progress_every=5,
    )
    engine_rows: list[dict[str, Any]] = []
    if shard is None:
        recs = _collect_records(store, exp, "exp11_engine")
        for rec in recs:
            vname = str(rec["run_id"]).replace("p33_exp11_engine_", "")
            engine_rows.append(_row_from_record(rec, {"variant": vname}))
        engine_rows.sort(key=lambda r: str(r.get("variant")))
    payload = {
        "schema": "phase3_3_exp11_neutralization_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "factor": "log_float_market_cap",
        "horizon_days": 5,
        "n_dates_used": int(n_days_used),
        "variants": variants,
        "methods": list(methods),
        "ic": ic_rows,
        "group_returns": group_rows,
        "monotonicity_rank_corr": mono,
        "extreme_returns": ext_rows,
        "fama_macbeth": fm_rows,
        "multiple_testing": {
            "ic_bh_fdr": {"family": "all IC rows across variants/methods/horizons", "n_tests": len(ic_rows), "fields": ["ic_hac_q", "rank_ic_hac_q"]},
            "fama_macbeth_bh_fdr": {"family": "all Fama-MacBeth model x transform rows", "n_tests": len(fm_rows), "field": "hac_q"},
            "not_adjusted_tables": ["group_returns", "extreme_returns"],
            "note": "Benjamini-Hochberg FDR q-values attached to IC and Fama-MacBeth tables; group/extreme tables and exp4/exp12 families are reported unadjusted and treated as exploratory.",
        },
        "collinearity": collinearity,
        "residual_distribution": resid_summary,
        "engine_rows": engine_rows,
        "notes": [
            "All regressions are per-date cross-sectional (no full-sample fitting, no look-ahead).",
            "Forward returns are execution-aware labels (next-open entry -> close t+5 / t+20, marked at last valid close).",
            "OLS/Huber use standardized levels; rank-OLS uses per-date percentile ranks; Huber IRLS weights standardized levels.",
            "Residual engine backtests use weekly OLS-level residuals as the override factor (bottom-30, lower residual = cheaper float cap than predicted by exposures); rank-OLS/Huber are IC diagnostics only.",
            "Inference: Newey-West HAC t (lag h-1), block bootstrap (block max(4h, 20), 300 draws), and Fama-MacBeth slopes with HAC t across dates; BH-FDR q-values attached to IC and FM rows.",
            "Collinearity: log(float_market_cap) = log(market_cap) + log(float_ratio) is a deterministic identity; variant designs are checked for rank, condition number and VIF. Never include all three and interpret coefficients.",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp11_neutralization.json", _clean(payload))
    _write_parquet(out / "exp11_ic.parquet", ic_rows)
    _write_parquet(out / "exp11_groups.parquet", group_rows)
    _write_parquet(out / "exp11_extreme.parquet", ext_rows)
    _write_parquet(out / "exp11_fama_macbeth.parquet", fm_rows)
    return _clean(payload)


# ================================================================== Exp 12
def _matched_picked_total(mr: dict[str, Any]) -> float:
    """Total peers actually chosen: nearest picks + bucket exact + both fallbacks."""
    return float(
        (mr.get("nearest_picked") or 0)
        + (mr.get("exact") or 0)
        + (mr.get("fallback_first_var") or 0)
        + (mr.get("fallback_uniform") or 0)
    )


def _matched_unmatched(mr: dict[str, Any], n_pick: float, n_tgt: float) -> float:
    """Explicit unmatched count; bucket pick() never emits one, so infer the
    shortfall (targets - picked, e.g. exhausted pool) rather than reporting 0."""
    n_unmatched = float(mr.get("unmatched") or 0)
    if n_tgt > 0:
        n_unmatched = max(n_unmatched, n_tgt - n_pick)
    return n_unmatched


def run_exp12(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    e12 = exp.get("exp12") or {}
    n_seeds = int(e12.get("seeds", 100))
    variants = e12.get("variants") or {}
    max_dist = float(e12.get("max_match_distance", 0.25))
    bucket_subset = {"total_cap", "float_cap", "industry", "total_cap_industry_liquidity"}
    tasks: list[BatchTask] = []
    desc: dict[str, Any] = {}
    for vname in sorted(variants):
        variables = list((variants[vname] or {}).get("variables") or [])
        for seed in range(n_seeds):
            if not variables:
                cfg = _base(
                    exp, strategy="random_selection", factor="", top_n=30,
                    random_seed=int(seed),
                )
                method, buckets = "uniform", 0
            else:
                cfg = _base(
                    exp, strategy="matched_random", factor="", top_n=30,
                    match_variables=tuple(variables),
                    match_target_factor="float_market_cap",
                    match_method="nearest",
                    match_max_distance=max_dist,
                    random_seed=int(seed),
                )
                method, buckets = "nearest", 0
            rid = f"p33_exp12_{vname}_{method}_s{int(seed):03d}"
            tasks.append(
                _task(
                    rid, cfg, seed=int(seed),
                    tags={"variant": vname, "method": method, "buckets": buckets, "seed": int(seed), "variables": variables},
                )
            )
            desc[rid] = {"variant": vname, "method": method, "match_buckets": buckets, "seed": int(seed), "variables": variables}
        if variables and vname in bucket_subset:
            for q in e12.get("bucket_quantiles") or [20, 100]:
                for seed in range(n_seeds):
                    cfg = _base(
                        exp, strategy="matched_random", factor="", top_n=30,
                        match_variables=tuple(variables),
                        match_target_factor="float_market_cap",
                        match_method="bucket",
                        match_buckets=int(q),
                        random_seed=int(seed),
                    )
                    rid = f"p33_exp12_{vname}_bucket{int(q)}_s{int(seed):03d}"
                    tasks.append(
                        _task(
                            rid, cfg, seed=int(seed),
                            tags={"variant": vname, "method": "bucket", "buckets": int(q), "seed": int(seed), "variables": variables},
                        )
                    )
                    desc[rid] = {"variant": vname, "method": "bucket", "match_buckets": int(q), "seed": int(seed), "variables": variables}
    _, job_name = _run_tasks(
        store, exp, "exp12_matched_random", tasks, force=force, shard=shard,
        spec_extra="nearest_v1", job_prefix="exp12_matched_random", progress_every=20,
    )
    if shard is not None:
        return {"n_records": None}
    recs = _collect_records(store, exp, "exp12_matched_random")
    e0 = _ensure_exp0(store, exp)
    target = {
        k: e0["strategies"]["C"]["metrics"].get(k)
        for k in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown")
    }
    rows = []
    grouped: dict[tuple[str, str, int], list[dict[str, Any]]] = {}
    for rec in recs:
        rid = str(rec["run_id"])
        d = desc.get(rid) or {}
        if not d:
            continue
        row = _row_from_record(rec, d)
        info = rec.get("info") or {}
        mr = info.get("matched_random") or {}
        n_pick = _matched_picked_total(mr)
        n_tgt = float(mr.get("targets") or 0)
        smd = {}
        for k, v in mr.items():
            if k.startswith("smd_sum_"):
                var = k[len("smd_sum_"):]
                nv = float(mr.get(f"smd_n_{var}") or 0)
                smd[var + "_mean"] = (float(v) / nv) if nv > 0 else None
                smd[var + "_max"] = mr.get(f"smd_max_{var}")
        n_unmatched = _matched_unmatched(mr, n_pick, n_tgt)
        row["matched_stats"] = {
            "rebalances": mr.get("rebalances"),
            "targets": n_tgt,
            "picked": n_pick,
            "unmatched": n_unmatched,
            "matching_failure_rate": (n_unmatched / n_tgt) if n_tgt > 0 else None,
            "mean_distance": (float(mr.get("distance_sum") or 0) / n_pick) if n_pick > 0 else None,
            "max_distance": mr.get("distance_max"),
            "rmse_distance": (math.sqrt(float(mr.get("distance_sq_sum") or 0) / n_pick)) if n_pick > 0 else None,
            "industry_mismatch": mr.get("industry_mismatch"),
            "smd": smd,
            "bucket_exact": mr.get("exact"),
            "bucket_fallback_first": mr.get("fallback_first_var"),
            "bucket_fallback_uniform": mr.get("fallback_uniform"),
        }
        rows.append(row)
        grouped.setdefault((str(d["variant"]), str(d["method"]), int(d.get("match_buckets") or 0)), []).append(row)

    def _pct(values: list[float], tgt: float | None) -> dict[str, Any]:
        arr = np.asarray([v for v in values if v is not None and np.isfinite(v)], dtype=np.float64)
        if len(arr) == 0 or tgt is None:
            return {"n": int(len(arr))}
        return {
            "n": int(len(arr)),
            "mean": float(arr.mean()),
            "median": float(np.median(arr)),
            "std": float(arr.std(ddof=1)) if len(arr) > 1 else None,
            "min": float(arr.min()),
            "max": float(arr.max()),
            "target": float(tgt),
            "random_percentile_of_target": float(np.mean(arr <= tgt)),
            "empirical_p_one_sided": float((1 + int(np.sum(arr >= tgt))) / (len(arr) + 1)),
            "target_minus_random_mean": float(tgt - arr.mean()),
            "target_minus_random_median": float(tgt - np.median(arr)),
            "n_seeds_target_beats": int(np.sum(tgt > arr)),
        }

    summary_rows = []
    for (vname, method, buckets), rs in sorted(grouped.items()):
        stats = {}
        for metric in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown"):
            stats[metric] = _pct([r.get(metric) for r in rs], target.get(metric))
        # matching quality aggregates
        fail_rates = [r["matched_stats"]["matching_failure_rate"] for r in rs if r["matched_stats"]["matching_failure_rate"] is not None]
        mean_d = [r["matched_stats"]["mean_distance"] for r in rs if r["matched_stats"]["mean_distance"] is not None]
        max_d = [r["matched_stats"]["max_distance"] for r in rs if r["matched_stats"]["max_distance"] is not None]
        smd_vars: dict[str, list[float]] = {}
        for r in rs:
            for k, v in (r["matched_stats"].get("smd") or {}).items():
                if v is not None:
                    smd_vars.setdefault(k, []).append(float(v))
        fallback_rates: list[float] = []
        fallback_first_rates: list[float] = []
        exact_rates: list[float] = []
        industry_mismatch_rates: list[float] = []
        pick_rates: list[float] = []
        max_abs_smd: list[float] = []
        all_smd_ok: list[bool] = []
        for r in rs:
            ms = r["matched_stats"]
            nt = float(ms.get("targets") or 0)
            if nt > 0:
                fallback_rates.append(float(ms.get("bucket_fallback_uniform") or 0) / nt)
                fallback_first_rates.append(float(ms.get("bucket_fallback_first") or 0) / nt)
                exact_rates.append(float(ms.get("bucket_exact") or 0) / nt)
                industry_mismatch_rates.append(float(ms.get("industry_mismatch") or 0) / nt)
                pick_rates.append(float(ms.get("picked") or 0) / nt)
            smd_means = [
                abs(float(v)) for k, v in (ms.get("smd") or {}).items()
                if v is not None and k.endswith("_mean")
            ]
            if smd_means:
                max_abs_smd.append(max(smd_means))
                all_smd_ok.append(all(x <= 0.25 for x in smd_means))
        cum_vals = [r.get("cumulative_return") for r in rs if r.get("cumulative_return") is not None]
        n_unique_outcomes = len({round(float(x), 10) for x in cum_vals})
        summary_rows.append(
            {
                "variant": vname,
                "method": method,
                "match_buckets": buckets,
                "n_runs": len(rs),
                "metrics": stats,
                "matching_quality": {
                    "mean_matching_failure_rate": float(np.mean(fail_rates)) if fail_rates else None,
                    "max_matching_failure_rate": float(np.max(fail_rates)) if fail_rates else None,
                    "mean_of_mean_distance": float(np.mean(mean_d)) if mean_d else None,
                    "max_of_max_distance": float(np.max(max_d)) if max_d else None,
                    "mean_bucket_fallback_uniform_rate": float(np.mean(fallback_rates)) if fallback_rates else None,
                    "mean_bucket_fallback_first_var_rate": float(np.mean(fallback_first_rates)) if fallback_first_rates else None,
                    "mean_bucket_exact_rate": float(np.mean(exact_rates)) if exact_rates else None,
                    "mean_industry_mismatch_rate": float(np.mean(industry_mismatch_rates)) if industry_mismatch_rates else None,
                    "mean_pick_rate": float(np.mean(pick_rates)) if pick_rates else None,
                    "n_unique_cumulative_outcomes": int(n_unique_outcomes),
                    "deterministic_single_outcome": bool(len(cum_vals) > 1 and n_unique_outcomes == 1),
                    "mean_max_abs_smd": float(np.mean(max_abs_smd)) if max_abs_smd else None,
                    "max_abs_smd": float(np.max(max_abs_smd)) if max_abs_smd else None,
                    "fraction_runs_all_vars_abs_smd_le_0_25": float(np.mean(all_smd_ok)) if all_smd_ok else None,
                    "smd_balance_threshold": 0.25,
                    "smd_summary": {
                        k: {"mean": float(np.mean(v)), "max": float(np.max(v)), "n": len(v)}
                        for k, v in sorted(smd_vars.items())
                    },
                },
            }
        )
    payload = {
        "schema": "phase3_3_exp12_matched_random_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "target_strategy": "C smallest float market cap bottom 30",
        "target_metrics": target,
        "n_records": len(rows),
        "summary": summary_rows,
        "rows": rows,
        "notes": [
            "Matched random peers are drawn PIT from the same eligible universe as C (listing >= 250 trading days, legacy ST exclusion, etc.).",
            "nearest method: RMS rank distance in [0,1] over matching variables computed on the PIT candidate cross-section; max_match_distance=0.25; targets with no peer within the distance are marked unmatched and skipped (matching failure rate reported). SMD = |mean(target) - mean(picked)| / pooled SD averaged over rebalances.",
            "bucket method uses equal-count PIT buckets (20 or 100 quantiles); fallback order same first-variable bucket then uniform (flagged). With 100 quantiles a single-variable bucket has ~50 names, so for 30 targets most picks fall back to uniform (reported as mean_bucket_fallback_uniform_rate).",
            "SMD = |mean(target)-mean(picked)| / pooled SD per rebalance on the raw matching variable; balance threshold 0.25. Extreme-tail targets (smallest 30 float caps) have limited common support: SMD is expected to exceed 0.25 when matching on the selection variable itself; such variants cannot claim to have ruled out that style exposure.",
            "full_market uses uniform random 30 from the eligible universe with deterministic seeds.",
            "Empirical p = (1 + #{random >= target}) / (N+1) (finite-sample corrected one-sided). Random draws share the same market path and are not independent replications; 2016-2025 is exploratory, not out-of-sample.",
            "If matching failure rate is material or covariates remain imbalanced, the corresponding style-risk exposure is not claimed to be ruled out.",
            "Nearest-neighbour matching is deterministic given the target set and PIT cross-section (seeds only break exact distance ties), so repeated seeds often produce a single identical outcome (reported as deterministic_single_outcome / n_unique_cumulative_outcomes); empirical p for such variants is degenerate and must be read as a single deterministic matched-portfolio comparison, not a 100-draw null distribution. Stochastic draws come from full_market and bucket variants (20/100 quantiles).",
            "picked = nearest_picked + exact + fallback_first_var + fallback_uniform; unmatched = max(explicit unmatched, targets - picked) so bucket pool exhaustion is reported even though matched_random_pick() has no explicit unmatched counter.",
            "All 19 variant×method empirical p-values equal the finite-sample minimum 1/101; a Benjamini-Hochberg FDR adjustment across this 19-test family leaves q = 0.0099 (the largest rank gives m/m * p = p). The p-values are not adjusted across separate tables/families and random draws share one market path.",
            "SMD is computed on raw matching-variable levels: for extreme-tail targets (bottom-30 float caps) peers can be rank-adjacent yet far in raw level, so SMD can be large even when quantile distance is small. Variants with SMD > 0.25 do not rule out the corresponding style exposure.",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp12_matched_random.json", _clean(payload))
    _write_parquet(out / "exp12_matched_random_runs.parquet", [{k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in rows])
    _write_parquet(out / "exp12_matched_random_summary.parquet", [
        {
            "variant": s["variant"], "method": s["method"], "match_buckets": s["match_buckets"],
            "n_runs": s["n_runs"],
            **{f"{m}_{k}": v for m in ("cumulative_return", "annualized_return", "sharpe", "max_drawdown") for k, v in s["metrics"][m].items() if k in ("mean", "median", "target", "random_percentile_of_target", "empirical_p_one_sided")},
            "mean_matching_failure_rate": s["matching_quality"]["mean_matching_failure_rate"],
            "max_of_max_distance": s["matching_quality"]["max_of_max_distance"],
        }
        for s in summary_rows
    ])
    return _clean(payload)


# ================================================================== Exp 13
def _rank_matrix(values: np.ndarray, elig: np.ndarray) -> np.ndarray:
    out = np.full(values.shape, np.nan, dtype=np.float64)
    for di in range(values.shape[0]):
        ok = elig[di] & np.isfinite(values[di])
        if ok.sum() < 2:
            continue
        out[di, ok] = _rank01(values[di, ok].astype(np.float64))
    return out


def run_exp13(
    store: DataStore,
    exp: dict[str, Any],
    *,
    force: bool = False,
    progress: Any = None,
    shard: tuple[int, int] | None = None,
) -> dict[str, Any]:
    out = exp_out(store, exp)
    if shard is not None:
        # all portfolios are full runs in one process; no sharding needed
        return {"rows": []}
    panel = load_panel(store, exp, progress=progress)
    elig = panel.eligibility(st_source="legacy")
    fcap = _factor(panel, "float_market_cap")
    mcap = _factor(panel, "market_cap")
    vol = _factor(panel, "volatility_20")
    amt = _factor(panel, "amount_mean_20")
    rev = _factor(panel, "reversal_20")
    rf = _rank_matrix(fcap, elig)
    rv = _rank_matrix(vol, elig)
    ra = _rank_matrix(amt, elig)
    rr = _rank_matrix(rev, elig)
    fcap_cnt = np.sum(elig & np.isfinite(fcap), axis=1, keepdims=True).astype(np.float64)
    # top-5% extreme reversal mask (highest reversal_20 = largest 20d declines)
    extreme_rev = np.isfinite(rr) & (rr >= 0.95)
    score_b = np.where(np.isfinite(rf) & np.isfinite(rv), 0.5 * (rf + rv), np.nan)
    score_c = np.where(np.isfinite(rf) & np.isfinite(ra), 0.5 * (rf + ra), np.nan)
    # D: low float cap + moderate reversal (higher reversal_20 is better; extreme top 5% excluded)
    rev_hi = np.where(np.isfinite(rr), 1.0 - rr, np.nan)
    score_d = np.where(np.isfinite(rf) & np.isfinite(rev_hi) & ~extreme_rev, 0.5 * (rf + rev_hi), np.nan)
    score_g = np.where(np.isfinite(rf) & np.isfinite(ra) & np.isfinite(rv), (rf + ra + rv) / 3.0, np.nan)
    # H: volatility only within smallest 200 float-cap names
    in_top200 = np.isfinite(rf) & np.isfinite(fcap_cnt) & (fcap_cnt > 0) & (rf <= np.minimum(1.0, 200.0 / np.maximum(fcap_cnt, 1.0)))
    score_h = np.where(in_top200 & np.isfinite(vol), vol, np.nan)
    # I: float cap only within smallest 200, excluding |20d return| >= 20%
    extreme_move = np.isfinite(rev) & (np.abs(rev) >= 0.20)
    mask_i = (~in_top200) | extreme_move
    risk_filter = dict(
        st_data_source="merged",
        filter_exclude_st_unknown=True,
        filter_exclude_price_below=2.0,
        filter_exclude_recent_gap_days=20,
        filter_exclude_reversal_top_pct=5.0,
        filter_exclude_high_volatility_pct=5.0,
    )
    portfolios: dict[str, dict[str, Any]] = {
        "B_float_lowvol_rank": {
            "label": "float cap + low volatility rank composite",
            "override": (_weekly_override(panel, score_b), "score_b"), "config": {"factor": "float_market_cap", "top_n": 30},
        },
        "C_float_lowamount_rank": {
            "label": "float cap + low amount rank composite",
            "override": (_weekly_override(panel, score_c), "score_c"), "config": {"factor": "float_market_cap", "top_n": 30},
        },
        "D_float_moderate_reversal": {
            "label": "float cap + moderate reversal rank composite (extreme 5% reversal excluded)",
            "override": (_weekly_override(panel, score_d), "score_d"), "config": {"factor": "float_market_cap", "top_n": 30},
        },
        "E_float_risk_filter": {
            "label": "pure float cap + extreme risk filter", "override": None,
            "config": {"factor": "float_market_cap", "top_n": 30, **risk_filter},
        },
        "F_float_lowvol_risk_filter": {
            "label": "float cap + low volatility + extreme risk filter",
            "override": (_weekly_override(panel, score_b), "score_b"),
            "config": {"factor": "float_market_cap", "top_n": 30, **risk_filter},
        },
        "G_equal_rank_float_amount_vol": {
            "label": "equal-weight rank composite of float cap, amount, volatility",
            "override": (_weekly_override(panel, score_g), "score_g"), "config": {"factor": "float_market_cap", "top_n": 30},
        },
        "H_top200_float_lowvol": {
            "label": "within smallest 200 float cap: 30 lowest volatility",
            "override": (_weekly_override(panel, score_h), "score_h"),
            "config": {"strategy": "single_factor_bottom", "factor": "volatility_20", "top_n": 30},
        },
        "I_top200_float_no_extreme_moves": {
            "label": "within smallest 200 float cap: exclude |20d return|>=20%, equal-weight remaining",
            "override": (_weekly_override(panel, fcap.astype(np.float64), mask=mask_i), "score_i"),
            "config": {"strategy": "single_factor_bottom", "factor": "float_market_cap", "top_n": 0, "top_percentile": 100.0},
        },
    }
    rows: list[dict[str, Any]] = []
    # A pure float cap from exp0
    e0 = _ensure_exp0(store, exp)
    a_art = Path(str(e0["strategies"]["C"]["artifacts_dir"]))
    a_m = e0["strategies"]["C"]["metrics"]
    rows.append(
        {
            "portfolio": "A_pure_float_cap",
            "label": "pure smallest float market cap bottom 30 (exp0 C)",
            "run_id": e0["strategies"]["C"]["run_id"],
            "cumulative_return": a_m.get("cumulative_return"),
            "annualized_return": a_m.get("annualized_return"),
            "annualized_volatility": a_m.get("annualized_volatility"),
            "sharpe": a_m.get("sharpe"),
            "max_drawdown": a_m.get("max_drawdown"),
            "turnover_annualized": a_m.get("turnover_annualized"),
            "total_costs": a_m.get("total_costs"),
            "avg_position_count": a_m.get("avg_position_count"),
            "yearly_returns": e0["strategies"]["C"].get("yearly_returns"),
            "artifacts_dir": str(a_art),
        }
    )
    style_rows: list[dict[str, Any]] = []
    fac_for_style = {"float_market_cap": fcap, "market_cap": mcap, "amount_mean_20": amt, "volatility_20": vol, "reversal_20": rev}
    for pid, spec in portfolios.items():
        ov_frame, ov_id = spec["override"] if spec["override"] is not None else (None, "")
        cfg = _base(exp, strategy=str(spec["config"].get("strategy", "single_factor_bottom")), **{k: v for k, v in spec["config"].items() if k != "strategy"})
        rec = run_full_artifact(
            store, exp, cfg, f"p33_exp13_{pid}", force=force,
            factor_override_panel=ov_frame,
        )
        m = rec["metrics"]
        art = Path(str(rec["artifacts_dir"]))
        rows.append(
            {
                "portfolio": pid,
                "label": spec["label"],
                "run_id": rec["run_id"],
                "config_hash": rec.get("config_hash"),
                "cumulative_return": m.get("cumulative_return"),
                "annualized_return": m.get("annualized_return"),
                "annualized_volatility": m.get("annualized_volatility"),
                "sharpe": m.get("sharpe"),
                "max_drawdown": m.get("max_drawdown"),
                "turnover_annualized": m.get("turnover_annualized"),
                "total_costs": m.get("total_costs"),
                "avg_position_count": m.get("avg_position_count"),
                "avg_cash_weight": m.get("avg_cash_weight"),
                "yearly_returns": (rec.get("yearly_returns") or {}).get("strategy"),
                "artifacts_dir": str(art),
                "override_id": ov_id,
            }
        )
        _ = ov_frame
    # style exposures & return correlations from full artifacts
    scol = _symbol_col_map(panel)
    for r in rows:
        art = Path(str(r["artifacts_dir"]))
        if not (art / "signals.parquet").exists() or not (art / "daily.parquet").exists():
            continue
        sig = pl.read_parquet(art / "signals.parquet").filter(pl.col("selected"))
        style_acc: dict[str, list[float]] = {k: [] for k in fac_for_style}
        for d, grp in sig.group_by("date"):
            dd = d[0] if isinstance(d, tuple) else d
            di = panel.date_row(dd)
            if di is None:
                continue
            cols = np.array([scol[s] for s in grp["symbol"].to_list() if s in scol], dtype=np.int64)
            if len(cols) == 0:
                continue
            for k, arr in fac_for_style.items():
                e_ok = elig[di] & np.isfinite(arr[di])
                if e_ok.sum() < 10:
                    continue
                sel_ok = np.isfinite(arr[di, cols])
                if sel_ok.any():
                    sv = arr[di, cols][sel_ok]
                    pct = np.searchsorted(np.sort(arr[di, e_ok]), sv, side="left") / max(int(e_ok.sum()), 1)
                    style_acc[k].extend(pct.tolist())
        style_rows.append(
            {
                "portfolio": r["portfolio"],
                **{f"median_rank_pct_{k}": (float(np.median(v)) if v else None) for k, v in style_acc.items()},
            }
        )
        daily = pl.read_parquet(art / "daily.parquet").sort("date")
        r["daily_returns"] = daily["nav"].to_numpy().astype(np.float64)
        r["dates"] = daily["date"].to_list()
    # correlation matrix on common dates
    corr_rows = []
    valid_rows = [r for r in rows if "daily_returns" in r]
    for a in valid_rows:
        amap = {d: a["daily_returns"][j] / a["daily_returns"][j - 1] - 1.0 for j, d in enumerate(a["dates"]) if j > 0}
        for b in valid_rows:
            bmap = {d: b["daily_returns"][j] / b["daily_returns"][j - 1] - 1.0 for j, d in enumerate(b["dates"]) if j > 0}
            common = sorted(set(amap) & set(bmap))
            ra_ = np.array([amap[d] for d in common])
            rb_ = np.array([bmap[d] for d in common])
            corr_rows.append(
                {
                    "portfolio_a": a["portfolio"], "portfolio_b": b["portfolio"],
                    "n_days": len(common),
                    "daily_return_corr": float(np.corrcoef(ra_, rb_)[0, 1]) if len(common) > 2 else None,
                }
            )
    for r in rows:
        r.pop("daily_returns", None)
        r.pop("dates", None)
    payload = {
        "schema": "phase3_3_exp13_multifactor_v1",
        "research_stage": "exploratory",
        "data_version": store.compute_data_version(record=False),
        "config_hash": exp.get("config_hash"),
        "rows": rows,
        "style_exposures": style_rows,
        "return_correlations": corr_rows,
        "definitions": {
            "B": "mean(rank_float_cap_asc, rank_vol_asc); lower better; bottom 30",
            "C": "mean(rank_float_cap_asc, rank_amount_asc); lower better; bottom 30",
            "D": "mean(rank_float_cap_asc, 1 - rank_reversal20_asc); extreme top 5% reversal_20 (largest 20d losers) excluded; bottom 30",
            "E": "pure float cap bottom 30 with merged ST exclusion + ST-unknown exclusion + price<2 + 20d missing bars + exclude worst 5% 20d losers + exclude top 5% volatility",
            "F": "B composite with the same extreme risk filter as E",
            "G": "mean(rank_float_cap_asc, rank_amount_asc, rank_vol_asc); lower better; bottom 30",
            "H": "volatility_20 bottom 30 within the smallest 200 float-cap names (PIT)",
            "I": "smallest 200 float-cap names excluding |reversal_20|>=20% (large 20d moves), equal-weight ALL remaining names (top_percentile=100)",
        },
        "notes": [
            "Small pre-declared multi-factor pre-experiment only; no large parameter search and no historical-best portfolio is declared final.",
            "Composite scores are per-date PIT cross-sectional ranks; ranks computed over the eligible universe with finite factors.",
            "All portfolios share the frozen engine, cost, lot, limit, T+1 and delisting rules.",
        ],
        **_fp_meta(),
    }
    _write_json(out / "exp13_multifactor.json", _clean(payload))
    _write_parquet(out / "exp13_portfolios.parquet", [{k: v for k, v in r.items() if not isinstance(v, (dict, list))} for r in rows])
    _write_parquet(out / "exp13_style.parquet", style_rows)
    _write_parquet(out / "exp13_correlations.parquet", corr_rows)
    return _clean(payload)


# ================================================================== Exp 14
def run_exp14(store: DataStore, exp: dict[str, Any], *, force: bool = False, progress: Any = None) -> dict[str, Any]:
    from quantlab.experiments.phase33_shadow import run_exp14 as _run

    return _run(store, exp, force=force)
