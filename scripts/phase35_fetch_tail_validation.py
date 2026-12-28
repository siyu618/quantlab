"""Fetch supplemental SH/SZ small-cap / min-float-tail Tencent samples for masking validation.

The first validation sample accidentally included BSE 920xxx symbols (Tencent
returns empty for those with sz prefix); this adds SH/SZ-only tail samples.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parent))
from phase35_fetch_tencent import fetch_many  # noqa: E402

DATA = Path("/Users/zhiyutian/quantlab/data")
BASE = Path("/Users/zhiyutian/quantlab/artifacts/research/phase3_5")


def main() -> None:
    std = DATA / "standardized"
    stock_list = pl.read_parquet(std / "stock_list" / "all.parquet")
    shsz = set(
        stock_list.filter(pl.col("exchange").is_in(["SH", "SZ"]))["symbol"].to_list()
    )
    bars = (
        pl.scan_parquet(std / "stock_bars" / "**" / "*.parquet")
        .filter(pl.col("date").is_between(pl.date(2024, 6, 1), pl.date(2025, 12, 31)))
        .select(["symbol", "date", "close", "amount", "turnover_rate_pct"])
        .collect()
        .filter(pl.col("symbol").is_in(list(shsz)))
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
            pl.len().alias("n"),
        )
        .join(fsd.sort(["symbol", "date"]).group_by("symbol").last(), on="symbol", how="inner")
        .filter(pl.col("n") >= 200)
        .with_columns((pl.col("close") * pl.col("float_shares")).alias("float_cap"))
    )
    syms = sorted(snap["symbol"].to_list())
    print("eligible SH/SZ symbols", len(syms))
    small = snap.sort("float_cap").head(60)["symbol"].to_list()
    low_to = snap.sort("to_mean").head(20)["symbol"].to_list()
    targets = sorted(set(small) | set(low_to))
    out_dir = BASE / "tencent_validation"
    res = fetch_many(targets, out_dir, start="20160101", end="20251231", workers=8)
    print("fetch", {k: v for k, v in res.items() if k != "failed"}, "failed", len(res.get("failed") or {}))
    mp = BASE / "validation_sample_map.json"
    m = json.loads(mp.read_text(encoding="utf-8")) if mp.exists() else {}
    m["small_cap_shsz"] = small
    m["low_turnover_shsz"] = low_to
    m["min_float_tail_shsz"] = small[:30]
    mp.write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    print("updated sample map")


if __name__ == "__main__":
    main()
