"""Resumable fetch of Sina restricted-share unlock history for Phase 3.3 exp4.

Public endpoint: ak.stock_restricted_release_queue_sina(symbol='sh600000').
Columns observed: 代码, 名称, 解禁日期, 解禁数量(万股), 解禁股流通市值(亿元),
上市批次, 公告日期.  Used for POST-HOC event study only (never for selection).
"""

from __future__ import annotations

import argparse
import json
from concurrent.futures import ThreadPoolExecutor, as_completed

import polars as pl

from quantlab.config import Settings


def _symbols(store: Settings) -> list[str]:
    syms: set[str] = set()
    # C held symbols from Phase 3.2 C artifact trades
    tr = Settings().artifacts_dir / "backtests" / "p32_exp1_C_single_factor_bottom" / "trades.parquet"
    if tr.exists():
        syms |= set(pl.read_parquet(tr)["symbol"].unique().to_list())
    # top winners/losers from exp5 summary if available
    for p in (
        Settings().artifacts_dir / "experiments" / "phase3_3" / "exp5_symbol_pnl.parquet",
    ):
        if p.exists():
            df = pl.read_parquet(p).sort("total_pnl", descending=True)
            syms |= set(df.head(100)["symbol"].to_list()) | set(df.tail(100)["symbol"].to_list())
    return sorted(syms)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--workers", type=int, default=3)
    args = ap.parse_args()
    settings = Settings()
    out_dir = settings.artifacts_dir / "research" / "phase3_3" / "unlocks" / "sina_restricted"
    out_dir.mkdir(parents=True, exist_ok=True)
    syms = _symbols(settings)
    todo = [s for s in syms if not (out_dir / f"symbol={s}.parquet").exists()]

    def _fetch(sym: str) -> tuple[str, str]:
        import time

        import akshare as ak

        prefix = "sh" if sym.startswith("6") else "sz"
        last = ""
        for attempt in range(3):
            try:
                df = ak.stock_restricted_release_queue_sina(symbol=f"{prefix}{sym}")
                if df is None or df.empty:
                    frame = pl.DataFrame(schema={"代码": pl.String, "名称": pl.String, "解禁日期": pl.String, "解禁数量": pl.Float64, "解禁股流通市值": pl.Float64, "上市批次": pl.Int64, "公告日期": pl.String})
                else:
                    frame = pl.from_pandas(df)
                tmp = out_dir / f"symbol={sym}.parquet.tmp"
                frame.write_parquet(tmp)
                tmp.replace(out_dir / f"symbol={sym}.parquet")
                return sym, "ok"
            except Exception as exc:  # noqa: BLE001
                last = f"{type(exc).__name__}: {exc}"[:160]
                time.sleep(1.2 * (attempt + 1))
        return sym, f"failed:{last}"

    results: dict[str, str] = {}
    if todo:
        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as ex:
            futs = [ex.submit(_fetch, s) for s in todo]
            for fut in as_completed(futs):
                s, st = fut.result()
                results[s] = st
    payload = {
        "requested": len(syms),
        "cached_or_fetched": len(list(out_dir.glob("symbol=*.parquet"))),
        "fetched_now": sum(1 for v in results.values() if v == "ok"),
        "failed": sorted(s for s, v in results.items() if v.startswith("failed")),
        "failed_detail": {s: v for s, v in results.items() if v.startswith("failed")},
    }
    (settings.artifacts_dir / "research" / "phase3_3" / "unlocks" / "fetch_status.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps(payload, ensure_ascii=False)[:1200])


if __name__ == "__main__":
    main()
