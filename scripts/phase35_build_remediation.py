"""Phase 3.5 P0 — build the estimated float-share remediation overlay.

Reads cached Tencent daily bars for the 253 SH/SZ symbols delisted on/after
2016-01-01 (artifacts/research/phase3_5/tencent_delisted/), estimates a causal
daily float-share series (volume / turnover), labels quality tiers and writes
the overlay under artifacts/research/phase3_5/remediation/.  Never modifies
the raw or standardized warehouse files.

Also runs the masking validation on normal (Sina-covered) stocks when cached
Tencent validation bars + sample map exist.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from pathlib import Path

import polars as pl

from quantlab.data.remediation import (
    OVERLAY_VERSION,
    RemediationConfig,
    build_symbol_estimates,
    load_tencent_dir,
    masking_validation,
    quality_counts,
    write_overlay,
)

WH_DATA = Path("/Users/zhiyutian/quantlab/data")
WH_ART = Path("/Users/zhiyutian/quantlab/artifacts")
BASE = WH_ART / "research" / "phase3_5"


def _write_json(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)


def missing_delisted_symbols() -> list[str]:
    std = WH_DATA / "standardized"
    dl = pl.read_parquet(std / "delistings" / "all.parquet").filter(
        (pl.col("delist_date") >= pl.date(2016, 1, 1)) & pl.col("exchange").is_in(["SH", "SZ"])
    )
    fs = (
        pl.scan_parquet(std / "float_shares_daily" / "**" / "*.parquet")
        .select("symbol")
        .unique()
        .collect()
    )
    return sorted(dl.join(fs, on="symbol", how="anti")["symbol"].to_list())


def load_bars_dates(symbols: list[str]) -> dict[str, list[dt.date]]:
    std = WH_DATA / "standardized" / "stock_bars"
    out: dict[str, list[dt.date]] = {}
    for sym in symbols:
        p = std / f"symbol={sym}.parquet"
        if not p.exists():
            continue
        df = pl.read_parquet(p, columns=["symbol", "date"]).filter(
            pl.col("date").is_between(dt.date(2015, 1, 1), dt.date(2026, 12, 31))
        )
        if df.height:
            out[sym] = sorted(df["date"].to_list())
    return out


def load_share_capital(symbols: list[str]) -> pl.DataFrame:
    sc_dir = WH_DATA / "standardized" / "share_capital"
    frames = []
    for sym in symbols:
        p = sc_dir / f"symbol={sym}.parquet"
        if p.exists():
            frames.append(pl.read_parquet(p))
    if not frames:
        return pl.DataFrame()
    return pl.concat(frames, how="diagonal_relaxed")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--min-turnover", type=float, default=0.001)
    ap.add_argument("--skip-validation", action="store_true")
    args = ap.parse_args()
    base = BASE
    raw_dir = base / "tencent_delisted"
    if not raw_dir.exists() or not any(raw_dir.glob("symbol=*.parquet")):
        print("No Tencent delisted bars cached; run scripts/phase35_fetch_tencent.py first.", file=sys.stderr)
        sys.exit(2)
    symbols = missing_delisted_symbols()
    print(f"missing delisted symbols: {len(symbols)}")
    tencent = load_tencent_dir(raw_dir)
    print(f"tencent delisted frame: {tencent.height} rows, {tencent['symbol'].n_unique()} symbols")
    bar_dates = load_bars_dates(symbols)
    share_cap = load_share_capital(symbols)
    cfg = RemediationConfig(min_turnover=args.min_turnover)
    overlay, qualities = build_symbol_estimates(
        tencent,
        bar_dates_by_symbol=bar_dates,
        share_capital=share_cap,
        config=cfg,
    )
    qcounts = quality_counts(qualities)
    by_symbol = {q.symbol: q for q in qualities}
    fetched_symbols = set(tencent["symbol"].unique().to_list())
    no_data = sorted(set(symbols) - fetched_symbols)
    missing_after = sorted(set(symbols) - set(overlay["symbol"].unique().to_list()))
    print(f"overlay rows: {overlay.height}, symbols with usable estimates: {overlay['symbol'].n_unique() if overlay.height else 0}")
    print("quality counts:", qcounts)
    # scenario proxies for symbols still without usable estimates (for sensitivity only; NOT data)
    scen_dir = base / "remediation"
    scen_dir.mkdir(parents=True, exist_ok=True)
    ratios = [0.15, 0.25, 0.35, 0.50, 0.75, 1.0]
    scenario_rows = []
    for sym in missing_after:
        sc = share_cap.filter(pl.col("symbol") == sym).filter(pl.col("total_shares") > 0)
        if sc.height:
            sc = sc.sort("available_date" if "available_date" in sc.columns else "effective_date")
            last = sc.tail(1).to_dicts()[0]
            total = float(last.get("total_shares") or 0.0)
            q = by_symbol.get(sym)
            scenario_rows.append(
                {
                    "symbol": sym,
                    "total_shares_latest": total,
                    "total_shares_source": str(last.get("source") or ""),
                    "is_estimated_total": bool(last.get("is_estimated")),
                    "quality_tier": q.quality_tier if q else "unknown",
                    "confidence": q.confidence if q else "none",
                    "reasons": q.reasons if q else ["not_fetched"],
                    "scenario_float_shares": {str(r): total * r for r in ratios},
                }
            )
        else:
            q = by_symbol.get(sym)
            scenario_rows.append(
                {
                    "symbol": sym,
                    "total_shares_latest": None,
                    "quality_tier": q.quality_tier if q else "unknown",
                    "confidence": q.confidence if q else "none",
                    "reasons": q.reasons if q else ["not_fetched_no_total_shares"],
                    "scenario_float_shares": {str(r): None for r in ratios},
                }
            )
    meta = {
        "overlay_version": OVERLAY_VERSION,
        "data_version": "dv_2718f96460ed",
        "overlay_applies_to": "warehouse overlay only; raw/standardized data unchanged",
        "config": cfg.__dict__,
        "missing_delisted_symbols_total": len(symbols),
        "fetched_symbols": len(fetched_symbols),
        "symbols_without_tencent_data": no_data,
        "symbols_missing_usable_estimate": missing_after,
        "symbols_with_usable_estimate": int(overlay["symbol"].n_unique()) if overlay.height else 0,
        "quality_counts": qcounts,
        "n_valid_obs_total": int(sum(q.n_valid_obs for q in qualities)),
        "scenario_ratio_grid": ratios,
        "scenario_analysis_note": (
            "Scenario proxies (ratio x estimated total shares) are hypothetical sensitivity assumptions, "
            "not observed data, and cannot prove Alpha."
        ),
    }
    meta = write_overlay(overlay, scen_dir, qualities=qualities, metadata=meta)
    _write_json(
        scen_dir / "missing_symbol_scenarios.json",
        {
            "schema": "phase3_5_missing_float_scenarios_v1",
            "ratios": ratios,
            "rows": scenario_rows,
            "note": "Hypothetical proxies only; never treat as observed float shares.",
        },
    )
    print(json.dumps({k: meta[k] for k in ("rows", "symbols", "quality_counts", "symbols_without_tencent_data")}, ensure_ascii=False))

    # masking validation (normal stocks)
    val_dir = base / "tencent_validation"
    sample_map_path = base / "validation_sample_map.json"
    if not args.skip_validation and val_dir.exists() and any(val_dir.glob("symbol=*.parquet")):
        print("running masking validation on normal stocks...")
        val_bars = load_tencent_dir(val_dir)
        val_symbols = sorted(val_bars["symbol"].unique().to_list())
        true_daily = (
            pl.scan_parquet(WH_DATA / "standardized" / "float_shares_daily" / "**" / "*.parquet")
            .filter(pl.col("symbol").is_in(val_symbols))
            .select(["symbol", "date", "float_shares"])
            .collect()
        )
        categories = {}
        if sample_map_path.exists():
            categories = json.loads(sample_map_path.read_text(encoding="utf-8"))
        res = {
            "all": masking_validation(val_bars, true_daily, categories=None, min_turnover=args.min_turnover),
            "by_category": {},
        }
        for cname, syms in categories.items():
            sub_syms = sorted(set(syms) & set(val_symbols))
            if not sub_syms:
                continue
            res["by_category"][cname] = masking_validation(
                val_bars.filter(pl.col("symbol").is_in(sub_syms)),
                true_daily.filter(pl.col("symbol").is_in(sub_syms)),
                categories=None,
                min_turnover=args.min_turnover,
            )
        # also evaluate existing cached Phase 3.3 Tencent samples (extra independent normal sample)
        cache33 = WH_ART / "research" / "phase3_3" / "validation" / "tencent_bars"
        if cache33.exists() and any(cache33.glob("symbol=*.parquet")):
            b33 = load_tencent_dir(cache33)
            s33 = sorted(b33["symbol"].unique().to_list())
            t33 = (
                pl.scan_parquet(WH_DATA / "standardized" / "float_shares_daily" / "**" / "*.parquet")
                .filter(pl.col("symbol").is_in(s33))
                .select(["symbol", "date", "float_shares"])
                .collect()
            )
            res["phase3_3_cached_sample"] = masking_validation(
                b33, t33, categories=None, min_turnover=args.min_turnover
            )
        _write_json(scen_dir / "masking_validation.json", res)
        print("masking validation metrics (all):", json.dumps(res["all"].get("metrics") or {}))
    else:
        print("validation bars not yet available; skipping masking validation")


if __name__ == "__main__":
    main()
