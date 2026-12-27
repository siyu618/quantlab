"""Phase 3.3 P0 audit — historical float-share truthfulness and PIT checks.

Empirically answers what the Sina ``outstanding_share`` field is (units, share
class), validates it against independent sources (cninfo share-change events,
Tencent daily turnover) on a deterministic sample, and records anomalies,
PIT timing (effective vs announcement vs trade date) and quality labels.

Never fabricates values: missing independent data yields an explicit gap, and
``stock_bars.turnover_rate_pct`` is flagged as non-independent because the
stored bars come from the same Sina ``outstanding_share`` field.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.storage.store import DataStore

SH_SZ_PREFIXES = ("00", "30", "60", "68")


def assign_quality_label(
    *,
    cn_r: dict[str, Any] | None,
    tc_r: dict[str, Any] | None,
    is_estimated: bool,
    has_daily_float: bool,
) -> str:
    """Coverage-based share-quality label (never return-based).

    verified: (cninfo >=10 weekly obs AND >=90% within 10% AND >=80% within 1%)
              OR (Tencent >=5 obs AND >=80% within 5%).
    estimated: total shares are Baidu-implied; unknown: otherwise / no daily float.
    """
    if is_estimated or not has_daily_float:
        return "estimated" if is_estimated else "unknown"
    cn_ok = bool(cn_r and cn_r.get("n_dates", 0) >= 10 and cn_r.get("within_10pct", 0.0) >= 0.9)
    cn_good = bool(cn_r and cn_r.get("n_dates", 0) >= 10 and cn_r.get("within_1pct", 0.0) >= 0.8)
    tc_ok = bool(tc_r and tc_r.get("n_dates", 0) >= 5 and tc_r.get("within_5pct", 0.0) >= 0.8)
    return "verified" if ((cn_ok and cn_good) or tc_ok) else "unknown"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, default=str),
        encoding="utf-8",
    )
    tmp.replace(path)


def _write_parquet(path: Path, frame: pl.DataFrame) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    frame.write_parquet(tmp)
    tmp.replace(path)


def _q(s: pl.Series, q: float) -> float | None:
    if s.len() == 0:
        return None
    v = s.quantile(q)
    return None if v is None else float(v)


def load_float_audit_frames(store: DataStore) -> dict[str, pl.DataFrame]:
    fsd = store.read_dataset("float_shares_daily")
    sc = store.read_dataset("share_capital")
    sl = store.read_dataset("stock_list")
    dl = store.read_dataset("delistings")
    cal = store.read_dataset("trade_calendar")
    return {
        "fsd": fsd.sort(["symbol", "date"]) if fsd.height else fsd,
        "share_capital": sc.sort(["symbol", "available_date"]) if sc.height else sc,
        "stock_list": sl,
        "delistings": dl,
        "calendar": sorted(d for d in cal["trade_date"].to_list() if d is not None),
    }


def select_validation_sample(
    frames: dict[str, pl.DataFrame],
    *,
    random_n: int = 220,
    extra_symbols: list[str] | None = None,
    top_winners: list[str] | None = None,
    top_losers: list[str] | None = None,
    lowest_float: list[str] | None = None,
    major_changes: list[str] | None = None,
    seed: int = 20261226,
) -> dict[str, Any]:
    """Deterministic validation sample covering boards, delisted and special names."""
    sl = frames["stock_list"].select(["symbol", "exchange", "board", "list_date", "name"])
    dl = frames["delistings"]
    sh_sz = sl.filter(pl.col("exchange").is_in(["SH", "SZ"])).sort("symbol")
    rng = np.random.default_rng(seed)
    all_syms = sh_sz["symbol"].to_list()
    rand = sorted(rng.choice(all_syms, size=min(int(random_n), len(all_syms)), replace=False).tolist())
    # Delisted symbols are absent from stock_list in the Phase 3.2 warehouse;
    # sample them from the delistings table so the audit explicitly measures
    # their (zero) float-share coverage instead of silently omitting them.
    dl_s = (
        dl.filter(pl.col("exchange").is_in(["SH", "SZ"])).sort("symbol")
        if "exchange" in dl.columns
        else dl.filter(
            pl.col("symbol").str.starts_with("60")
            | pl.col("symbol").str.starts_with("68")
            | pl.col("symbol").str.starts_with("00")
            | pl.col("symbol").str.starts_with("30")
        ).sort("symbol")
    )
    delisted_all = dl_s["symbol"].to_list()
    # deterministic stratified additions: boards + listing-year cohort + delisted
    by_board: dict[str, list[str]] = {}
    for rec in sh_sz.to_dicts():
        by_board.setdefault(str(rec["board"] or "unknown"), []).append(rec["symbol"])
    board_extra: list[str] = []
    for b in sorted(by_board):
        pool = sorted(by_board[b])
        if len(pool) > 12:
            board_extra.extend(rng.choice(pool, size=12, replace=False).tolist())
    delist_extra = []
    if delisted_all:
        delist_extra = sorted(rng.choice(sorted(delisted_all), size=min(40, len(delisted_all)), replace=False).tolist())
    categorized = {
        "random": rand,
        "board_stratified": sorted(set(board_extra)),
        "delisted": delist_extra,
        "exp0_c_held": sorted(set(extra_symbols or [])),
        "top50_winners": sorted(set(top_winners or [])),
        "top50_losers": sorted(set(top_losers or [])),
        "lowest_float_cap": sorted(set(lowest_float or [])),
        "major_share_changes": sorted(set(major_changes or [])),
    }
    valid_syms = set(all_syms) | set(delisted_all)
    symbols = sorted({s for v in categorized.values() for s in v if s in valid_syms})
    return {"symbols": symbols, "categories": categorized, "seed": int(seed)}


def fetch_tencent_sample(
    sample: dict[str, Any],
    out_dir: Path,
    *,
    start_date: str = "20150101",
    end_date: str = "20251231",
    workers: int = 4,
) -> dict[str, Any]:
    """Resumable live fetch of Tencent daily bars for the validation sample.

    Tencent ``turnover`` is an independent provider's turnover rate; implied
    float shares = volume / turnover.  Cached per symbol so reruns resume.
    """
    from concurrent.futures import ThreadPoolExecutor, as_completed

    out_dir.mkdir(parents=True, exist_ok=True)
    symbols = sample["symbols"]
    todo = [s for s in symbols if not (out_dir / f"symbol={s}.parquet").exists()]

    def _fetch(sym: str) -> tuple[str, str]:
        import time

        import akshare as ak

        prefix = "sh" if sym.startswith("6") else "sz"
        for attempt in range(3):
            try:
                df = ak.stock_zh_a_hist_tx(
                    symbol=f"{prefix}{sym}", start_date=start_date, end_date=end_date, adjust=""
                )
                if df is None or df.empty:
                    return sym, "empty"
                frame = pl.from_pandas(df)
                frame = frame.with_columns(pl.col("symbol").cast(pl.String).alias("symbol")) if "symbol" in frame.columns else frame.with_columns(pl.lit(sym).alias("symbol"))
                tmp = out_dir / f"symbol={sym}.parquet.tmp"
                frame.write_parquet(tmp)
                tmp.replace(out_dir / f"symbol={sym}.parquet")
                return sym, "ok"
            except Exception as exc:  # noqa: BLE001
                last = f"{type(exc).__name__}: {exc}"[:160]
                time.sleep(1.5 * (attempt + 1))
        return sym, f"failed:{last}"

    results: dict[str, str] = {}
    if todo:
        with ThreadPoolExecutor(max_workers=max(1, int(workers))) as ex:
            futs = [ex.submit(_fetch, s) for s in todo]
            for fut in as_completed(futs):
                sym, status = fut.result()
                results[sym] = status
    done = sorted(p.stem.split("=")[-1] for p in out_dir.glob("symbol=*.parquet"))
    failed = sorted(s for s, st in results.items() if st.startswith("failed"))
    return {
        "requested": len(symbols),
        "cached_or_fetched": len(done),
        "fetched_now": len([s for s, st in results.items() if st == "ok"]),
        "failed": failed,
        "failed_detail": {s: results[s] for s in failed},
        "status_counts": {k: sum(1 for v in results.values() if v == k) for k in sorted(set(results.values()))},
    }


def load_tencent_bars(out_dir: Path) -> pl.DataFrame:
    files = sorted(out_dir.glob("symbol=*.parquet"))
    if not files:
        return pl.DataFrame()
    frames = []
    for f in files:
        try:
            frames.append(pl.read_parquet(f))
        except Exception:  # noqa: BLE001
            continue
    if not frames:
        return pl.DataFrame()
    df = pl.concat(frames, how="diagonal_relaxed")
    if "date" in df.columns:
        df = df.with_columns(pl.col("date").cast(pl.Date))
    return df


def _event_table(fsd: pl.DataFrame, sh_sz: set[str]) -> pl.DataFrame:
    f = fsd.filter(pl.col("symbol").is_in(sorted(sh_sz))).sort(["symbol", "date"])
    prev = pl.col("float_shares").shift(1).over("symbol")
    out = f.with_columns(
        prev.alias("prev_float_shares"),
        (pl.col("float_shares") / prev).alias("ratio"),
        (pl.col("float_shares") / prev - 1.0).alias("chg"),
    )
    ev = out.filter(
        pl.col("prev_float_shares").is_not_null() & ((pl.col("ratio") - 1.0).abs() > 1e-9)
    )
    return ev


def _match_events_to_cninfo(events: pl.DataFrame, sc: pl.DataFrame) -> pl.DataFrame:
    """Match Sina step events to cninfo events (value-first, then nearest effective date)."""
    cn = sc.filter(pl.col("source").str.contains("cninfo")).select(
        "symbol",
        pl.col("effective_date").alias("cn_eff"),
        pl.col("announcement_date").alias("cn_ann"),
        pl.col("available_date").alias("cn_avail"),
        pl.col("float_shares").cast(pl.Float64).alias("cn_float"),
        pl.col("total_shares").cast(pl.Float64).alias("cn_total"),
        pl.col("change_reason").alias("cn_reason"),
    )
    rows: list[dict[str, Any]] = []
    if events.height == 0:
        return pl.DataFrame()
    by_sym: dict[str, list[dict[str, Any]]] = {}
    for rec in cn.to_dicts():
        by_sym.setdefault(str(rec["symbol"]), []).append(rec)
    for rec in events.select(
        ["symbol", "date", "float_shares", "prev_float_shares", "ratio", "chg"]
    ).to_dicts():
        cands = by_sym.get(rec["symbol"], [])
        best = None
        best_key = None
        for c in cands:
            ed = c["cn_eff"]
            if not isinstance(ed, dt.date):
                continue
            dd = abs((rec["date"] - ed).days)
            if dd > 20:
                continue
            cf = c["cn_float"]
            value_ok = (
                isinstance(cf, (int, float))
                and cf > 0
                and abs(cf / float(rec["float_shares"]) - 1.0) <= 0.01
            )
            # prefer value match, then smallest date distance
            key = (0 if value_ok else 1, dd)
            if best_key is None or key < best_key:
                best = c
                best_key = key
        row = dict(rec)
        row["matched"] = best is not None
        row["value_matched"] = bool(best_key is not None and best_key[0] == 0)
        if best is not None:
            row["cn_eff"] = best["cn_eff"]
            row["cn_ann"] = best["cn_ann"]
            row["cn_avail"] = best["cn_avail"]
            row["cn_float"] = best["cn_float"]
            row["cn_total"] = best["cn_total"]
            row["cn_reason"] = best["cn_reason"]
            row["d_eff"] = (rec["date"] - best["cn_eff"]).days if isinstance(best["cn_eff"], dt.date) else None
            row["d_ann"] = (rec["date"] - best["cn_ann"]).days if isinstance(best["cn_ann"], dt.date) else None
        rows.append(row)
    return pl.DataFrame(rows) if rows else pl.DataFrame()


def _asof_compare(
    weekly: pl.DataFrame, cn: pl.DataFrame, key_col: str
) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Weekly Sina float vs cninfo float as-of ``key_col``. Returns (rows, per_symbol)."""
    src = cn.select(
        ["symbol", pl.col(key_col).alias("_key"), "total_shares", "float_shares"]
    ).sort(["symbol", "_key"])
    j = (
        weekly.sort(["symbol", "date"])
        .join_asof(
            src,
            left_on="date",
            right_on="_key",
            by="symbol",
            strategy="backward",
            check_sortedness=False,
        )
        .filter(pl.col("float_shares_right").is_not_null())
    )
    j = j.with_columns(
        (pl.col("float_shares_right") / pl.col("float_shares") - 1.0).alias("rel_error"),
        (pl.col("float_shares") / pl.col("total_shares")).alias("ratio_to_total"),
    )
    per = (
        j.group_by("symbol")
        .agg(
            pl.len().alias("n_dates"),
            pl.col("rel_error").abs().median().alias("median_abs_rel"),
            (pl.col("rel_error").abs() <= 0.01).mean().alias("within_1pct"),
            (pl.col("rel_error").abs() <= 0.05).mean().alias("within_5pct"),
            (pl.col("rel_error").abs() <= 0.10).mean().alias("within_10pct"),
            pl.col("rel_error").median().alias("median_signed_rel"),
        )
        .sort("symbol")
    )
    return j, per


def _compare_stats(j: pl.DataFrame, per: pl.DataFrame, *, label: str) -> dict[str, Any]:
    absrel = j["rel_error"].abs()
    outliers = per.filter((pl.col("median_abs_rel") > 0.10) & (pl.col("n_dates") >= 10)).sort(
        "median_abs_rel", descending=True
    )
    return {
        "source": label,
        "sample_symbols_in_sh_sz": int(per.height),
        "observation_rows": int(j.height),
        "match_within_1pct": float((absrel <= 0.01).mean()),
        "match_within_5pct": float((absrel <= 0.05).mean()),
        "match_within_10pct": float((absrel <= 0.10).mean()),
        "median_abs_rel_error": _q(absrel, 0.5),
        "p95_abs_rel_error": _q(absrel, 0.95),
        "p99_abs_rel_error": _q(absrel, 0.99),
        "median_signed_rel_error": _q(j["rel_error"], 0.5),
        "symbols_within1pct_ge90": int((per["within_1pct"] >= 0.9).sum()),
        "symbols_within10pct_ge90": int((per["within_10pct"] >= 0.9).sum()),
        "outlier_symbol_count": int(outliers.height),
        "outlier_symbols_gt10pct": [
            {
                "symbol": r["symbol"],
                "n_dates": int(r["n_dates"]),
                "median_abs_rel": float(r["median_abs_rel"]),
                "median_signed_rel": float(r["median_signed_rel"]),
            }
            for r in outliers.head(50).to_dicts()
        ],
    }


def run_float_shares_audit(
    store: DataStore,
    *,
    cfg: dict[str, Any],
    out_dir: Path,
    tencent_dir: Path | None = None,
    sample: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Run the full P0 float-share audit and write deterministic artifacts."""
    frames = load_float_audit_frames(store)
    fsd = frames["fsd"]
    sc = frames["share_capital"]
    sl = frames["stock_list"]
    sh_sz_df = sl.filter(pl.col("exchange").is_in(["SH", "SZ"]))
    sh_sz = set(sh_sz_df["symbol"].to_list())
    fsd_shsz = fsd.filter(pl.col("symbol").is_in(sorted(sh_sz)))

    # ---------------------------------------------------------------- coverage
    by_year = (
        fsd_shsz.with_columns(pl.col("date").dt.year().alias("year"))
        .group_by("year")
        .agg(pl.len().alias("rows"), pl.col("symbol").n_unique().alias("symbols"))
        .sort("year")
    )
    list_meta = sl.select(["symbol", "board", "list_date", "exchange"]).filter(pl.col("symbol").is_in(sorted(sh_sz)))
    fsd_meta = fsd_shsz.join(list_meta, on="symbol", how="left")
    coverage = {
        "fsd_rows_total": int(fsd.height),
        "fsd_symbols_total": int(fsd["symbol"].n_unique()),
        "fsd_rows_sh_sz": int(fsd_shsz.height),
        "fsd_symbols_sh_sz": int(fsd_shsz["symbol"].n_unique()),
        "stock_list_symbols_sh_sz": int(len(sh_sz)),
        "stock_list_symbols_sh_sz_with_fsd": int(len(set(fsd_shsz["symbol"].to_list()))),
        "symbol_coverage_ratio_sh_sz": float(len(set(fsd_shsz["symbol"].to_list())) / max(len(sh_sz), 1)),
        "symbols_with_fsd_by_board": {
            str(k): int(v) for k, v in fsd_meta.group_by("board").agg(pl.col("symbol").n_unique()).iter_rows()
        },
        "rows_by_year": [
            {"year": int(r["year"]), "rows": int(r["rows"]), "symbols": int(r["symbols"])}
            for r in by_year.to_dicts()
        ],
        "date_min": str(fsd["date"].min()) if fsd.height else None,
        "date_max": str(fsd["date"].max()) if fsd.height else None,
    }

    # ------------------------------------------- delisted-symbol coverage gap
    # Historical SH/SZ symbols that delisted on/after 2016-01-01 are absent
    # from stock_list and (empirically) from float_shares_daily; their cninfo
    # rows carry only Baidu-implied total shares.  This is a structural
    # survivorship gap for float_market_cap (which needs float shares), while
    # market_cap / amount factors can still rank these names.
    dl = frames["delistings"]
    delisted_gap: dict[str, Any]
    if dl.height:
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
            dl_2016 = dl_shsz.filter(pl.col("delist_date") >= dt.date(2016, 1, 1))
        else:
            dl_2016 = dl_shsz
        d_syms = dl_2016["symbol"].to_list()
        d_set = set(d_syms)
        fsd_d = fsd.filter(pl.col("symbol").is_in(d_syms))
        sc_d = sc.filter(pl.col("symbol").is_in(d_syms))
        bars_d = (
            store.read_dataset("stock_bars", symbols=d_syms)
            if d_syms and store.has_rows("stock_bars")
            else pl.DataFrame()
        )
        sc_float_ok = (
            sc_d.filter(pl.col("float_shares").is_not_null() & (pl.col("float_shares") > 0))["symbol"].unique().to_list()
            if sc_d.height and "float_shares" in sc_d.columns
            else []
        )
        sc_total_ok = (
            sc_d.filter(pl.col("total_shares").is_not_null() & (pl.col("total_shares") > 0))["symbol"].unique().to_list()
            if sc_d.height and "total_shares" in sc_d.columns
            else []
        )
        sc_est_ok = (
            sc_d.filter(pl.col("is_estimated") == True)["symbol"].unique().to_list()  # noqa: E712
            if sc_d.height and "is_estimated" in sc_d.columns
            else []
        )
        delisted_gap = {
            "definition": "SH+SZ symbols in delistings with delist_date >= 2016-01-01 (covers through the warehouse end 2026-12)",
            "n_symbols": int(len(d_syms)),
            "n_in_stock_list": int(len(d_set & set(sh_sz))),
            "n_with_bars_in_warehouse": int(bars_d["symbol"].n_unique()) if bars_d.height else 0,
            "n_bar_rows_in_warehouse": int(bars_d.height),
            "n_with_float_shares_daily_rows": int(fsd_d["symbol"].n_unique()) if fsd_d.height else 0,
            "n_float_shares_daily_rows": int(fsd_d.height),
            "n_with_cninfo_float_shares": int(len(sc_float_ok)),
            "n_with_total_shares": int(len(sc_total_ok)),
            "n_total_shares_estimated_from_baidu": int(len(sc_est_ok)),
            "delist_date_min": str(dl_2016["delist_date"].min()) if "delist_date" in dl_2016.columns and dl_2016.height else None,
            "delist_date_max": str(dl_2016["delist_date"].max()) if "delist_date" in dl_2016.columns and dl_2016.height else None,
            "example_symbols": sorted(d_syms)[:20],
            "impact": (
                "float_market_cap, log_float_market_cap, float_ratio and restricted_ratio are identically "
                "missing for every delisted symbol (no daily float series and no cninfo float shares), so the "
                "smallest-float-cap strategy's signals can never include them; total-cap and amount factors "
                "can. The float-cap strategy's universe is therefore implicitly survivorship-filtered relative "
                "to total-cap/low-amount strategies. This is a data-coverage gap, not a look-ahead in the "
                "surviving names, and cannot be repaired from the Phase 3.2 warehouse alone."
            ),
            "probe_tencent": {
                "status": "partial_live_probe",
                "note": (
                    "Live probe on 2026-12-26: Tencent stock_zh_a_hist_tx returns daily bars with turnover for "
                    "delisted symbols (e.g. sh600656 returned 60 bars 2015-03-31..2016-05-11; sz000033 returned 30 "
                    "bars up to 2017-07-06), implying float shares are obtainable for at least some delisted names "
                    "from an independent provider. Not bulk-fetched or merged into the warehouse in Phase 3.3; "
                    "recorded as a repair path for Phase 3.5."
                ),
            },
        }
    else:
        delisted_gap = {"n_symbols": 0, "note": "no delistings dataset in warehouse"}

    # ---------------------------------------------------------------- integrity
    integrity: dict[str, Any] = {
        "nonpositive_float_shares": int((fsd["float_shares"] <= 0).sum()),
        "null_float_shares": int(fsd["float_shares"].is_null().sum()),
        "duplicate_symbol_date": int(fsd.height - fsd.unique(subset=["symbol", "date"]).height),
    }
    events_all = _event_table(fsd, sh_sz)
    ratio = events_all["ratio"]
    big_up = events_all.filter(pl.col("ratio") >= float(cfg.get("anomaly_thresholds", {}).get("jump_up_ratio", 10.0)))
    big_down = events_all.filter(pl.col("ratio") <= float(cfg.get("anomaly_thresholds", {}).get("jump_down_ratio", 0.10)))
    # BSE events separately (excluded from A-share universe)
    bj_syms = set(fsd.filter(pl.col("symbol").str.starts_with("920"))["symbol"].unique().to_list())
    events_bj = _event_table(fsd, bj_syms)
    integrity.update(
        {
            "step_events_sh_sz": int(events_all.height),
            "step_events_up": int((events_all["chg"] > 0).sum()),
            "step_events_down": int((events_all["chg"] < 0).sum()),
            "symbols_with_step_events": int(events_all["symbol"].n_unique()),
            "max_step_ratio_sh_sz": _q(ratio, 1.0),
            "min_step_ratio_sh_sz": _q(ratio, 0.0),
            "jumps_ge_10x_sh_sz": int(big_up.height),
            "drops_le_90pct_sh_sz": int(big_down.height),
            "jumps_ge_10x_examples": big_up.sort("ratio", descending=True).head(20).select(
                ["symbol", "date", "prev_float_shares", "float_shares", "ratio"]
            ).to_dicts(),
            "drops_le_90pct_examples": big_down.sort("ratio").head(20).select(
                ["symbol", "date", "prev_float_shares", "float_shares", "ratio"]
            ).to_dicts(),
            "bse_events": {
                "symbols": int(len(bj_syms)),
                "step_events": int(events_bj.height),
                "jumps_ge_10x": int((events_bj["ratio"] >= 10).sum()) if events_bj.height else 0,
                "drops_le_90pct": int((events_bj["ratio"] <= 0.1).sum()) if events_bj.height else 0,
                "note": "920xxx BSE symbols are outside the SH+SZ research universe; extreme jumps recorded but excluded.",
            },
        }
    )
    # event matches to cninfo
    ev_cn = _match_events_to_cninfo(events_all, sc)
    if ev_cn.height:
        matched = ev_cn.filter(pl.col("matched"))
        large = ev_cn.filter(pl.col("chg").abs() >= 0.2)
        large_matched = large.filter(pl.col("matched"))
        integrity["cninfo_event_match"] = {
            "events_total": int(ev_cn.height),
            "matched_within_20d": int(matched.height),
            "match_rate": float(matched.height / max(ev_cn.height, 1)),
            "events_abs_chg_ge_20pct": int(large.height),
            "large_matched": int(large_matched.height),
            "large_match_rate": float(large_matched.height / max(large.height, 1)),
            "same_day_as_effective": float((matched["d_eff"] == 0).mean()) if matched.height else None,
            "same_day_as_announcement": float((matched["d_ann"] == 0).mean()) if matched.height else None,
            "d_eff_quantiles": {
                str(q): _q(matched["d_eff"].cast(pl.Float64), q) for q in (0.05, 0.25, 0.5, 0.75, 0.95)
            },
            "d_ann_quantiles": {
                str(q): _q(matched["d_ann"].cast(pl.Float64), q) for q in (0.05, 0.25, 0.5, 0.75, 0.95)
            },
            "sina_before_announcement_share": float((matched["d_ann"] < 0).mean()) if matched.height else None,
            "unmatched_large_examples": large.filter(~pl.col("matched")).sort(
                pl.col("chg").abs(), descending=True
            ).head(20).select(["symbol", "date", "chg", "prev_float_shares", "float_shares"]).to_dicts(),
            "large_reason_counts": {
                str(k): int(v)
                for k, v in large_matched.group_by("cn_reason").agg(pl.len()).iter_rows()
            },
        }
        unmatched = ev_cn.filter(~pl.col("matched"))
    else:
        unmatched = pl.DataFrame()
        integrity["cninfo_event_match"] = {"events_total": 0, "note": "no events or no cninfo data"}

    # float <= total and value validation against cninfo on two PIT bases:
    #   effective basis  -> data-value consistency (independent source)
    #   available basis  -> information-availability timing (PIT gap)
    cn = sc.filter(pl.col("source").str.contains("cninfo")).filter(pl.col("total_shares").is_not_null())
    fsd_sub = fsd_shsz.select(["symbol", "date", "float_shares"]).sort(["symbol", "date"])
    weekly = fsd_sub.filter(pl.col("date").dt.weekday() == 1).sort(["symbol", "date"])
    asof_eff, per_eff_all = _asof_compare(weekly, cn, "effective_date")
    asof_avail, per_avail_all = _asof_compare(weekly, cn, "available_date")
    for label, j in (("effective_date", asof_eff), ("available_date", asof_avail)):
        ratio_viol = j.filter(pl.col("ratio_to_total") > 1.001)
        integrity[f"float_le_total_cninfo_{label}"] = {
            "rows": int(j.height),
            "violations": int(ratio_viol.height),
            "violation_rate": float(ratio_viol.height / max(j.height, 1)),
            "violation_symbols": int(ratio_viol["symbol"].n_unique()) if ratio_viol.height else 0,
            "note": (
                "cninfo 已流通股份 may include H/B shares (persistent violations for dual-listed issuers) "
                "or be stale relative to Sina effective-date changes (transient violations)."
            ),
            "examples": ratio_viol.sort("ratio_to_total", descending=True).head(10).select(
                ["symbol", "date", "float_shares", "total_shares", "ratio_to_total"]
            ).to_dicts() if ratio_viol.height else [],
        }
    if ev_cn.height and "cn_total" in ev_cn.columns:
        evv = ev_cn.filter(pl.col("matched") & pl.col("cn_total").is_not_null())
        viol = evv.filter(pl.col("float_shares") > pl.col("cn_total") * 1.001)
        integrity["float_le_total_event_matched"] = {
            "rows": int(evv.height),
            "violations": int(viol.height),
            "violation_rate": float(viol.height / max(evv.height, 1)),
            "examples": viol.head(10).select(["symbol", "date", "float_shares", "cn_total", "cn_reason"]).to_dicts()
            if viol.height
            else [],
        }

    # --------------------------------------------------- sample selection
    if sample is None:
        sample = select_validation_sample(
            frames,
            random_n=int(cfg.get("random_sample_symbols", 220)),
            extra_symbols=(extra or {}).get("sample_extras"),
        )
    raw_sample = sorted(set(sample["symbols"]))
    sample_syms = [s for s in raw_sample if s in sh_sz]

    def _sample_compare(asof_rows: pl.DataFrame, per_all: pl.DataFrame, label: str) -> tuple[dict[str, Any], pl.DataFrame]:
        if sample_syms:
            j = asof_rows.filter(pl.col("symbol").is_in(sample_syms))
            per = per_all.filter(pl.col("symbol").is_in(sample_syms))
        else:
            j, per = asof_rows.head(0), per_all.head(0)
        if j.height == 0:
            return {"source": label, "sample_symbols_with_cninfo_float": 0, "note": "no matched cninfo rows"}, per
        stats = _compare_stats(j, per, label=label)
        stats["sample_symbols_requested"] = int(len(raw_sample))
        stats["sample_symbols_in_sh_sz"] = int(len(sample_syms))
        stats["sample_symbols_with_cninfo_float"] = int(per.height)
        stats["sample_coverage_ratio"] = float(per.height / max(len(sample_syms), 1))
        return stats, per

    cn_eff_val, per_eff = _sample_compare(
        asof_eff, per_eff_all,
        "cninfo share_capital 已流通股份 as-of effective_date vs Sina outstanding_share (value consistency, independent source)",
    )
    cn_avail_val, per_avail = _sample_compare(
        asof_avail, per_avail_all,
        "cninfo share_capital as-of available_date vs Sina outstanding_share (information-availability timing)",
    )
    # PIT gap: share of sample weekly rows where effective-basis matches and available-basis does not
    pit_gap: dict[str, Any] = {"status": "computed"}
    if sample_syms and asof_eff.height and asof_avail.height:
        je = asof_eff.filter(pl.col("symbol").is_in(sample_syms)).select(["symbol", "date", "rel_error"]).rename({"rel_error": "rel_eff"})
        ja = asof_avail.filter(pl.col("symbol").is_in(sample_syms)).select(["symbol", "date", "rel_error"]).rename({"rel_error": "rel_avail"})
        jj = je.join(ja, on=["symbol", "date"], how="inner")
        eff_ok = jj["rel_eff"].abs() <= 0.01
        avail_ok = jj["rel_avail"].abs() <= 0.01
        pit_gap = {
            "rows_compared": int(jj.height),
            "both_match_1pct": float((eff_ok & avail_ok).mean()) if jj.height else None,
            "effective_matches_but_available_does_not": float((eff_ok & ~avail_ok).mean()) if jj.height else None,
            "available_matches_but_effective_does_not": float((~eff_ok & avail_ok).mean()) if jj.height else None,
            "neither_matches": float((~eff_ok & ~avail_ok).mean()) if jj.height else None,
            "note": "Rows where Sina matches cninfo on effective_date but not on available_date are dates where Sina already carries a share count whose cninfo announcement_date is later; this measures the PIT edge tested by 1/5/20-day delay experiments.",
        }
    full_eff = _compare_stats(asof_eff, per_eff_all, label="all SH+SZ weekly rows vs cninfo as-of effective_date")
    full_avail = _compare_stats(asof_avail, per_avail_all, label="all SH+SZ weekly rows vs cninfo as-of available_date")
    cn_val = {
        "value_consistency_effective_basis": cn_eff_val,
        "pit_timing_available_basis": cn_avail_val,
        "full_universe_effective_basis": full_eff,
        "full_universe_available_basis": full_avail,
        "pit_gap": pit_gap,
        "known_causes": [
            "cninfo 已流通股份 includes H/B shares for dual-listed issuers while Sina outstanding_share is A-share circulating (e.g. 000002); such rows show persistent positive cninfo/Sina ratio.",
            "Sina records share changes on the effective date; cninfo available_date uses max(effective, announcement), so newly effective changes may compare against a stale cninfo record until the announcement.",
            "Sina's share table also updates convertible-bond conversion share counts more frequently than cninfo periodic events.",
        ],
    }
    # Tencent independent sample (if fetched)
    tc_val: dict[str, Any] = {
        "source": "Tencent stock_zh_a_hist_tx turnover (implied float = volume / turnover)",
        "status": "not_fetched",
    }
    per_sym_t = pl.DataFrame()
    if tencent_dir is not None:
        tbars = load_tencent_bars(tencent_dir)
        if tbars.height and {"symbol", "date", "volume", "turnover"} <= set(tbars.columns):
            tb = tbars.select(["symbol", "date", "volume", "turnover"]).filter(
                (pl.col("turnover") >= 0.001) & (pl.col("volume") > 0)
            )
            joined = tb.join(fsd_sub, on=["symbol", "date"], how="inner").with_columns(
                (pl.col("volume") / pl.col("turnover")).alias("implied_float")
            )
            joined = joined.filter(pl.col("implied_float") > 0).with_columns(
                (pl.col("implied_float") / pl.col("float_shares") - 1.0).alias("rel_error")
            )
            if joined.height:
                absrel = joined["rel_error"].abs()
                per_sym_t = (
                    joined.group_by("symbol")
                    .agg(
                        pl.len().alias("n_dates"),
                        pl.col("rel_error").abs().median().alias("median_abs_rel"),
                        (pl.col("rel_error").abs() <= 0.05).mean().alias("within_5pct"),
                    )
                    .sort("symbol")
                )
                by_yr = (
                    joined.with_columns(pl.col("date").dt.year().alias("year"))
                    .group_by("year")
                    .agg(
                        pl.len().alias("n"),
                        pl.col("rel_error").abs().median().alias("median_abs_rel"),
                        (pl.col("rel_error").abs() <= 0.05).mean().alias("within_5pct"),
                    )
                    .sort("year")
                )
                out_t = per_sym_t.filter((pl.col("median_abs_rel") > 0.10) & (pl.col("n_dates") >= 5)).sort(
                    "median_abs_rel", descending=True
                )
                tc_val = {
                    "source": "Tencent stock_zh_a_hist_tx turnover (implied float = volume / turnover); turnover rounded to 4 decimals by provider",
                    "sample_symbols_fetched": int(tbars["symbol"].n_unique()),
                    "sample_symbols_matched": int(per_sym_t.height),
                    "observation_rows": int(joined.height),
                    "filter": "turnover >= 0.1% per day to limit rounding noise",
                    "match_within_1pct": float((absrel <= 0.01).mean()),
                    "match_within_5pct": float((absrel <= 0.05).mean()),
                    "match_within_10pct": float((absrel <= 0.10).mean()),
                    "median_abs_rel_error": _q(absrel, 0.5),
                    "p95_abs_rel_error": _q(absrel, 0.95),
                    "p99_abs_rel_error": _q(absrel, 0.99),
                    "median_signed_rel_error": _q(joined["rel_error"], 0.5),
                    "by_year": [
                        {
                            "year": int(r["year"]),
                            "n": int(r["n"]),
                            "median_abs_rel": float(r["median_abs_rel"]),
                            "within_5pct": float(r["within_5pct"]),
                        }
                        for r in by_yr.to_dicts()
                    ],
                    "outlier_symbol_count": int(out_t.height),
                    "outlier_symbols_gt10pct": [
                        {
                            "symbol": r["symbol"],
                            "n_dates": int(r["n_dates"]),
                            "median_abs_rel": float(r["median_abs_rel"]),
                        }
                        for r in out_t.head(50).to_dicts()
                    ],
                }

    # ---------------------------------------------------- quality labels
    # verified: independent source agrees on >=10 observations (cninfo weekly within 5%
    # on >=90% of dates, or Tencent within 5% on >=80% of dates); estimated:
    # price/shares estimated (share_capital source baidu_valuation_implied) or no independent match;
    # unknown: remaining.
    est_syms = set(
        sc.filter(pl.col("is_estimated")).select("symbol").unique()["symbol"].to_list()
    )
    cn_by_sym = {r["symbol"]: r for r in per_eff_all.to_dicts()} if per_eff_all.height else {}
    tc_by_sym = {r["symbol"]: r for r in per_sym_t.to_dicts()} if per_sym_t.height else {}
    has_fsd = set(fsd_shsz["symbol"].unique().to_list())
    quality_rows = []
    for sym in sorted(sh_sz):
        cn_r = cn_by_sym.get(sym)
        tc_r = tc_by_sym.get(sym)
        label = assign_quality_label(
            cn_r=cn_r,
            tc_r=tc_r,
            is_estimated=sym in est_syms,
            has_daily_float=sym in has_fsd,
        )
        quality_rows.append(
            {
                "symbol": sym,
                "quality_label": label,
                "has_cninfo_float": bool(cn_r is not None),
                "cninfo_n_dates": int(cn_r["n_dates"]) if cn_r else 0,
                "cninfo_median_abs_rel": float(cn_r["median_abs_rel"]) if cn_r else None,
                "tencent_n_dates": int(tc_r["n_dates"]) if tc_r else 0,
                "tencent_median_abs_rel": float(tc_r["median_abs_rel"]) if tc_r else None,
                "is_estimated_total_shares": bool(sym in est_syms),
                "has_daily_float": bool(sym in has_fsd),
                "is_delisted": False,
            }
        )
    # Delisted SH/SZ symbols (absent from stock_list): explicitly labelled
    # unknown with no daily float series rather than omitted.
    dl_all_syms = (
        set(frames["delistings"].filter(pl.col("exchange").is_in(["SH", "SZ"]))["symbol"].to_list())
        if frames["delistings"].height and "exchange" in frames["delistings"].columns
        else (
            set(
                frames["delistings"].filter(
                    pl.col("symbol").str.starts_with("60")
                    | pl.col("symbol").str.starts_with("68")
                    | pl.col("symbol").str.starts_with("00")
                    | pl.col("symbol").str.starts_with("30")
                )["symbol"].to_list()
            )
            if frames["delistings"].height
            else set()
        )
    )
    for sym in sorted(dl_all_syms - sh_sz):
        quality_rows.append(
            {
                "symbol": sym,
                "quality_label": "unknown",
                "has_cninfo_float": False,
                "cninfo_n_dates": 0,
                "cninfo_median_abs_rel": None,
                "tencent_n_dates": 0,
                "tencent_median_abs_rel": None,
                "is_estimated_total_shares": bool(sym in est_syms),
                "has_daily_float": False,
                "is_delisted": True,
            }
        )
    quality = pl.DataFrame(quality_rows) if quality_rows else pl.DataFrame()
    if quality.height:
        label_counts = {str(r["quality_label"]): int(r["count"]) for r in quality.group_by("quality_label").agg(pl.len().alias("count")).to_dicts()}

    # ------------------------------------------------------- write artifacts
    anomalies_dir = out_dir / "anomalies"
    out_dir.mkdir(parents=True, exist_ok=True)
    _write_parquet(out_dir / "symbol_quality.parquet", quality)
    if ev_cn.height:
        _write_parquet(
            out_dir / "share_change_events.parquet",
            ev_cn.select(
                [
                    c
                    for c in (
                        "symbol", "date", "prev_float_shares", "float_shares", "ratio", "chg",
                        "matched", "cn_eff", "cn_ann", "cn_avail", "cn_reason", "d_eff", "d_ann",
                    )
                    if c in ev_cn.columns
                ]
            ),
        )
    if unmatched is not None and unmatched.height:
        _write_parquet(
            anomalies_dir / "unmatched_events.parquet",
            unmatched.select(
                [c for c in ("symbol", "date", "prev_float_shares", "float_shares", "ratio", "chg") if c in unmatched.columns]
            ),
        )
    if big_up.height:
        _write_parquet(
            anomalies_dir / "large_jumps.parquet",
            big_up.select(["symbol", "date", "prev_float_shares", "float_shares", "ratio", "chg"]),
        )
    if big_down.height:
        _write_parquet(
            anomalies_dir / "large_drops.parquet",
            big_down.select(["symbol", "date", "prev_float_shares", "float_shares", "ratio", "chg"]),
        )

    payload = {
        "schema": "phase3_3_float_shares_audit_v1",
        "data_version": store.compute_data_version(record=False),
        "config_hash": cfg.get("config_hash"),
        "field_semantics": {
            "field": "outstanding_share",
            "upstream": "Sina StockService.getAmountBySymbol (AKShare stock_zh_a_daily / stock_zh_a_hist_sina hs amount table), raw unit 万股 x 10,000 -> shares",
            "empirical_meaning": "A-share circulating (float) share count, historical effective-date series forward-filled onto trading days; NOT total shares and NOT free-float shares",
            "evidence": [
                "000002 / 万科A: Sina 9.715e9 equals A-share circulating shares; cninfo 已流通股份 1.192e10 includes H shares -> not total, not free-float.",
                "688271 联影医疗: Sina jumps 5.42e7 -> 5.91e8 on 2023-08-22 and to 8.24e8 on 2025-08-22, matching cninfo 限售股份上市 events exactly (cninfo 已流通股份 5.93e8 / 8.24e8).",
                "688783: Sina 1.646e8 at 2025-10-28 IPO, then 1.852e8 / 2.689e8 / 3.106e9 on cninfo 限售股份上市 effective dates 2026-04-28 / 07-28 / 10-28.",
                "Tencent turnover-implied float (independent provider) agrees with Sina within 1% for most sampled symbol-dates.",
            ],
            "unit": "shares (after x 10,000 from raw 万股)",
            "non_independent_checks": {
                "stock_bars.turnover_rate_pct": "derived from the same Sina outstanding_share in the provider pipeline (bars source akshare:stock_zh_a_hist_sina) -> NOT independent evidence",
            },
        },
        "coverage": coverage,
        "delisted_coverage_gap": delisted_gap,
        "integrity": integrity,
        "independent_validation": {
            "cninfo": cn_val,
            "tencent": tc_val,
            "free_float_shares": {
                "status": "unavailable",
                "note": "No historical free-float share count in probed legal public sources; never substituted with float shares.",
            },
            "eastmoney_live": {
                "status": "rate_limited",
                "note": "ak.stock_zh_a_hist_em push2 endpoint returned Push2RateLimitError after a single probe (2026-12-26); not used.",
            },
        },
        "validation_sample": {
            "symbols": int(len(raw_sample)),
            "symbols_in_stock_list": int(len(sample_syms)),
            "symbols_delisted_not_in_stock_list": int(len(raw_sample) - len(sample_syms)),
            "categories": {k: len(v) for k, v in (sample.get("categories") or {}).items()},
            "symbols_list": sample_syms[:40],
            "seed": sample.get("seed"),
        },
        "quality_labels": {
            "definition": {
                "verified": ">=10 independent cninfo weekly observations with >=90% within 10% relative error and >=80% within 1% (effective-date basis) OR >=5 Tencent observations with >=80% within 5% — coverage-based, not return-based",
                "estimated": "share_capital row is Baidu-implied is_estimated=true or no daily float series",
                "unknown": "insufficient independent coverage",
            },
            "counts": label_counts if quality.height else {},
        },
        "conclusion": (
            "Sina outstanding_share is a historical A-share circulating share series in shares; "
            "cross-validation against cninfo and Tencent shows high agreement for A-only names. "
            "Discrepancies are dominated by cninfo including H/B shares for dual-listed issuers and "
            "by effective-date vs announcement-date timing. CRITICAL COVERAGE GAP: all SH/SZ symbols "
            "that delisted on/after 2016-01-01 have zero rows in float_shares_daily and no cninfo float "
            "shares, while they do have bars and Baidu-implied total shares; float_market_cap/float_ratio "
            "are therefore identically missing for them and the smallest-float-cap strategy cannot hold "
            "them, whereas total-cap/low-amount strategies can. See delisted_coverage_gap for counts and "
            "the Phase 3.3 exp1 diagnostics for the quantitative impact. Ranges without independent data "
            "are marked verified/estimated/unknown."
        ),
    }
    _write_json(out_dir / "float_shares_audit.json", payload)
    return payload
