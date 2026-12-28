"""Phase 3.5 — resumable fetch of Tencent historical daily bars (for float-share remediation & validation).

Tencent `stock_zh_a_hist_tx` returns date/open/close/high/low/volume/turnover/amount.
`volume` is shares and `turnover` is a decimal fraction of outstanding float shares, so
implied float shares = volume / turnover.  Data are raw third-party observations; estimated
float shares derived from them are labelled `estimated` (never official) in every artifact.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import polars as pl

WH_DATA = Path("/Users/zhiyutian/quantlab/data")
WH_ART = Path("/Users/zhiyutian/quantlab/artifacts")
BASE = WH_ART / "research" / "phase3_5"


def delisted_symbols() -> list[str]:
    dl = pl.read_parquet(WH_DATA / "standardized" / "delistings" / "all.parquet")
    dl = dl.filter(
        (pl.col("delist_date") >= pl.date(2016, 1, 1))
        & pl.col("exchange").is_in(["SH", "SZ"])
    )
    fs = (
        pl.scan_parquet(WH_DATA / "standardized" / "float_shares_daily" / "**" / "*.parquet")
        .select("symbol")
        .unique()
        .collect()
    )
    missing = dl.join(fs, on="symbol", how="anti")
    return sorted(missing["symbol"].to_list())


def validation_samples() -> dict[str, list[str]]:
    """Deterministic samples of *normal* (Sina-covered) stocks for masking validation."""
    import numpy as np

    rng = np.random.default_rng(20261228)
    std = WH_DATA / "standardized"
    bars = (
        pl.scan_parquet(std / "stock_bars" / "**" / "*.parquet")
        .filter(pl.col("date").is_between(pl.date(2024, 6, 1), pl.date(2025, 12, 31)))
        .select(["symbol", "date", "close", "volume", "amount", "turnover_rate_pct"])
        .collect()
    )
    fsd = (
        pl.scan_parquet(std / "float_shares_daily" / "**" / "*.parquet")
        .filter(pl.col("date") >= pl.date(2024, 1, 1))
        .select(["symbol", "date", "float_shares"])
        .collect()
    )
    snap = (
        bars.sort(["symbol", "date"])
        .group_by("symbol")
        .agg(
            pl.col("close").last().alias("close"),
            pl.col("turnover_rate_pct").mean().alias("to_mean"),
            pl.col("amount").mean().alias("amt_mean"),
            pl.len().alias("n"),
        )
        .join(fsd.sort(["symbol", "date"]).group_by("symbol").last(), on="symbol", how="inner")
        .filter(pl.col("n") >= 200)
        .with_columns((pl.col("close") * pl.col("float_shares")).alias("float_cap"))
    )
    syms = sorted(snap["symbol"].to_list())
    picks: dict[str, list[str]] = {}
    picks["random"] = sorted(rng.choice(syms, size=min(80, len(syms)), replace=False).tolist())
    s = snap.sort("float_cap")
    picks["small_cap"] = s.head(50)["symbol"].to_list()
    picks["min_float_tail"] = s.head(25)["symbol"].to_list()
    picks["large_cap"] = s.tail(25)["symbol"].to_list()
    picks["low_turnover"] = snap.sort("to_mean").head(40)["symbol"].to_list()
    picks["high_turnover"] = snap.sort("to_mean", descending=True).head(25)["symbol"].to_list()
    # share-change events >=20% change in float shares
    f2 = (
        pl.scan_parquet(std / "float_shares_daily" / "**" / "*.parquet")
        .filter(pl.col("date").is_between(pl.date(2016, 1, 1), pl.date(2025, 12, 31)))
        .select(["symbol", "date", "float_shares"])
        .collect()
    )
    ev = (
        f2.sort(["symbol", "date"])
        .with_columns(
            (pl.col("float_shares") / pl.col("float_shares").shift(1).over("symbol") - 1).alias("chg")
        )
        .filter(pl.col("chg").abs() >= 0.20)
        .group_by("symbol")
        .len()
        .sort("len", descending=True)
    )
    picks["share_change"] = ev.head(40)["symbol"].to_list()
    # ST ever (historical trading-status / name proxy)
    st = pl.read_parquet(std / "st_status" / "all.parquet")
    st_syms = sorted(set(st["symbol"].to_list()) & set(syms))
    picks["st"] = sorted(rng.choice(st_syms, size=min(40, len(st_syms)), replace=False).tolist()) if st_syms else []
    return {k: sorted(set(v)) for k, v in picks.items() if v}


def _fetch(sym: str, out_dir: Path, start: str, end: str) -> tuple[str, str]:
    import akshare as ak

    f = out_dir / f"symbol={sym}.parquet"
    if f.exists():
        return sym, "cached"
    prefix = "sh" if sym.startswith("6") else "sz"
    last = ""
    for attempt in range(3):
        try:
            df = ak.stock_zh_a_hist_tx(
                symbol=f"{prefix}{sym}", start_date=start, end_date=end, adjust=""
            )
            if df is None or df.empty:
                return sym, "empty"
            frame = pl.from_pandas(df)
            if "date" in frame.columns:
                frame = frame.with_columns(pl.col("date").cast(pl.Date))
            frame = frame.with_columns(pl.lit(sym).alias("symbol"))
            tmp = f.with_suffix(".parquet.tmp")
            frame.write_parquet(tmp)
            tmp.replace(f)
            return sym, "ok"
        except Exception as exc:  # noqa: BLE001
            last = f"{type(exc).__name__}: {exc}"[:160]
            time.sleep(1.0 * (attempt + 1))
    return sym, f"failed:{last}"


def fetch_many(
    symbols: list[str], out_dir: Path, *, start: str, end: str, workers: int = 8
) -> dict:
    out_dir.mkdir(parents=True, exist_ok=True)
    todo = [s for s in symbols if not (out_dir / f"symbol={s}.parquet").exists()]
    results: dict[str, str] = {}
    t0 = time.time()
    if todo:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(_fetch, s, out_dir, start, end): s for s in todo}
            for done, fut in enumerate(as_completed(futs), start=1):
                sym, st = fut.result()
                results[sym] = st
                if done % 20 == 0 or done == len(todo):
                    print(f"[{out_dir.name}] {done}/{len(todo)} elapsed={time.time()-t0:.1f}s", flush=True)
    done_files = sorted(p.stem.split("=")[-1] for p in out_dir.glob("symbol=*.parquet"))
    failed = {s: st for s, st in results.items() if st.startswith("failed")}
    return {
        "requested": len(symbols),
        "cached": len(symbols) - len(todo),
        "fetched": sum(1 for v in results.values() if v == "ok"),
        "empty": sorted(s for s, v in results.items() if v == "empty"),
        "failed": failed,
        "files": len(done_files),
        "elapsed_s": round(time.time() - t0, 2),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--group", choices=["delisted", "validation", "all"], default="delisted")
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--start", default="20150101")
    ap.add_argument("--end", default="20261231")
    args = ap.parse_args()
    summary: dict = {"start": args.start, "end": args.end}
    if args.group in ("delisted", "all"):
        syms = delisted_symbols()
        summary["delisted"] = fetch_many(
            syms, BASE / "tencent_delisted", start=args.start, end=args.end, workers=args.workers
        )
        print("delisted:", json.dumps(summary["delisted"], ensure_ascii=False), flush=True)
    if args.group in ("validation", "all"):
        samples = validation_samples()
        all_syms = sorted({s for v in samples.values() for s in v})
        out = BASE / "tencent_validation"
        summary["validation_samples"] = {k: len(v) for k, v in samples.items()}
        summary["validation_fetch"] = fetch_many(
            all_syms, out, start="20160101", end="20251231", workers=args.workers
        )
        (BASE / "validation_sample_map.json").write_text(
            json.dumps(samples, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        print("validation:", json.dumps(summary["validation_fetch"], ensure_ascii=False), flush=True)
    (BASE / "tencent_fetch_summary.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print("DONE", json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
