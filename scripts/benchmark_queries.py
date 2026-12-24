"""Performance benchmarks for the warehouse query layer (Phase 1.5).

Runs each benchmark in a child process so peak RSS and wall time are measured
cleanly; writes results to ``artifacts/performance/`` (git-ignored).

Usage:
    uv run python scripts/benchmark_queries.py                 # all cases
    uv run python scripts/benchmark_queries.py --case one_stock_10y
    uv run python scripts/benchmark_queries.py --output-dir /path/to/artifacts/performance
"""

from __future__ import annotations

import argparse
import json
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from quantlab.config import Settings  # noqa: E402
from quantlab.storage.store import DataStore  # noqa: E402
from quantlab.timeutil import now_iso, utc_now  # noqa: E402

CASES = (
    "one_stock_10y",
    "one_day_full_market",
    "full_market_last_20d",
    "full_market_20d_return",
    "full_market_20d_volatility",
)


def _peak_rss_bytes() -> int:
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    # macOS reports bytes, Linux reports KiB.
    return int(rss if sys.platform == "darwin" else rss * 1024)


def _expected_dates(store: DataStore, n: int = 21) -> list[str]:
    """Last ``n`` trade dates <= latest bar date in stock_bars."""
    import duckdb

    con = duckdb.connect(str(store.settings.duckdb_path))
    try:
        last = con.execute("SELECT MAX(date) FROM stock_bars").fetchone()[0]
        rows = con.execute(
            "SELECT trade_date FROM trade_calendar WHERE trade_date <= ? "
            "ORDER BY trade_date DESC LIMIT ?",
            [last, n],
        ).fetchall()
        dates = sorted(r[0] for r in rows)
        return [d.isoformat() if hasattr(d, "isoformat") else str(d) for d in dates]
    finally:
        con.close()


def build_case(store: DataStore, case: str) -> tuple[str, str, dict[str, Any]]:
    """Return (description, SQL, params-meta)."""
    if case == "one_stock_10y":
        return (
            "One stock (600519) 10-year daily bars",
            "SELECT * FROM stock_bars WHERE symbol = '600519' "
            "AND date BETWEEN DATE '2015-01-01' AND DATE '2026-12-23' ORDER BY date",
            {},
        )
    if case == "one_day_full_market":
        dates = _expected_dates(store, 1)
        d = dates[0]
        return (
            f"One trading day's full-market bars (date={d})",
            f"SELECT symbol, open, high, low, close, volume, amount FROM stock_bars "
            f"WHERE date = DATE '{d}'",
            {"date": d},
        )
    dates21 = _expected_dates(store, 21)
    if len(dates21) < 21:
        raise RuntimeError(f"need 21 trading dates, found {len(dates21)}")
    d_start, d_end = dates21[0], dates21[-1]
    if case == "full_market_last_20d":
        start_20 = dates21[-20]
        return (
            f"Full market last 20 trading days ({start_20}..{d_end})",
            f"SELECT symbol, date, close, volume, amount FROM stock_bars "
            f"WHERE date BETWEEN DATE '{start_20}' AND DATE '{d_end}'",
            {"start": start_20, "end": d_end},
        )
    if case == "full_market_20d_return":
        return (
            f"Full-market 20-trading-day return (close {d_end} / close {d_start} - 1)",
            f"""
            SELECT symbol,
                   arg_max(close, date) / arg_min(close, date) - 1.0 AS ret_20d,
                   count(*) AS bars
            FROM stock_bars
            WHERE date BETWEEN DATE '{d_start}' AND DATE '{d_end}'
            GROUP BY symbol
            HAVING min(date) = DATE '{d_start}' AND max(date) = DATE '{d_end}'
            """,
            {"start": d_start, "end": d_end},
        )
    if case == "full_market_20d_volatility":
        return (
            "Full-market 20-day rolling volatility (annualized, sample std of daily returns)",
            f"""
            WITH px AS (
                SELECT symbol, date, close,
                       close / lag(close) OVER (PARTITION BY symbol ORDER BY date) - 1.0 AS ret
                FROM stock_bars
                WHERE date BETWEEN DATE '{d_start}' AND DATE '{d_end}'
            )
            SELECT symbol,
                   stddev_samp(ret) * sqrt(252.0) AS vol_20d_annualized,
                   count(ret) AS n_returns
            FROM px
            GROUP BY symbol
            HAVING count(ret) = 20
            """,
            {"start": d_start, "end": d_end},
        )
    raise ValueError(f"unknown case {case!r}")


def run_child(case: str, data_dir: str | None) -> dict[str, Any]:
    settings = Settings(data_dir=Path(data_dir) if data_dir else None)
    store = DataStore(settings)
    t_refresh = time.perf_counter()
    store.refresh_views()
    refresh_s = time.perf_counter() - t_refresh
    desc, sql, meta = build_case(store, case)
    import duckdb

    con = duckdb.connect(str(store.settings.duckdb_path))
    try:
        t0 = time.perf_counter()
        rel = con.sql(sql)
        rows = rel.fetchall()
        columns = list(rel.columns)
        query_s = time.perf_counter() - t0
    finally:
        con.close()
    sample_rows = rows[:3]
    scalar_preview = None
    if rows and len(columns) == 2 and isinstance(rows[0][1], (int, float)):
        values = [float(r[1]) for r in rows if r[1] is not None]
        if values:
            scalar_preview = {
                "symbols": len(rows),
                "min": round(min(values), 6),
                "max": round(max(values), 6),
                "mean": round(sum(values) / len(values), 6),
            }
    return {
        "case": case,
        "description": desc,
        "sql": sql.strip(),
        "params": meta,
        "rows": len(rows),
        "columns": columns,
        "sample_rows": [list(r) for r in sample_rows],
        "scalar_preview": scalar_preview,
        "query_seconds": round(query_s, 4),
        "view_refresh_seconds": round(refresh_s, 4),
        "child_peak_rss_bytes": _peak_rss_bytes(),
    }


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", choices=CASES)
    parser.add_argument("--child", action="store_true")
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--output-dir", default=None)
    args = parser.parse_args()
    if args.child:
        payload = run_child(args.case, args.data_dir)
        print("BENCHMARK_JSON:" + json.dumps(payload, ensure_ascii=False, default=str))
        return

    cases = [args.case] if args.case else list(CASES)
    settings = Settings(data_dir=Path(args.data_dir) if args.data_dir else None)
    out_dir = (
        Path(args.output_dir)
        if args.output_dir
        else (settings.artifacts_dir / "performance")
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    results: list[dict[str, Any]] = []
    errors: list[dict[str, Any]] = []
    for case in cases:
        t0 = time.perf_counter()
        cmd = [sys.executable, str(Path(__file__).resolve()), "--child", "--case", case]
        if args.data_dir:
            cmd += ["--data-dir", args.data_dir]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        wall = time.perf_counter() - t0
        payload = None
        for line in proc.stdout.splitlines():
            if line.startswith("BENCHMARK_JSON:"):
                payload = json.loads(line[len("BENCHMARK_JSON:") :])
        if proc.returncode != 0 or payload is None:
            errors.append(
                {
                    "case": case,
                    "returncode": proc.returncode,
                    "stderr_tail": proc.stderr[-1000:],
                    "stdout_tail": proc.stdout[-500:],
                }
            )
            print(f"[FAIL] {case}: rc={proc.returncode} {proc.stderr[-300:]}")
            continue
        payload["process_wall_seconds"] = round(wall, 4)
        results.append(payload)
        print(
            f"[OK] {case:<28} rows={payload['rows']:>9} "
            f"query={payload['query_seconds']:.3f}s "
            f"refresh={payload['view_refresh_seconds']:.3f}s "
            f"wall={wall:.2f}s rss={payload['child_peak_rss_bytes'] / 1e6:.1f}MB"
        )

    stamp = utc_now().strftime("%Y%m%dT%H%M%SZ")
    report = {
        "generated_at": now_iso(),
        "data_dir": str(settings.data_dir),
        "python": platform.python_version(),
        "platform": platform.platform(),
        "disk_usage_bytes": {
            "data_dir": _dir_size(settings.data_dir),
            "standardized": _dir_size(settings.data_dir / "standardized"),
            "raw": _dir_size(settings.data_dir / "raw"),
            "objects": _dir_size(settings.data_dir / "objects"),
            "meta_sqlite": (settings.data_dir / "meta.sqlite").stat().st_size
            if (settings.data_dir / "meta.sqlite").exists()
            else 0,
            "duckdb": (settings.data_dir / "quantlab.duckdb").stat().st_size
            if (settings.data_dir / "quantlab.duckdb").exists()
            else 0,
        },
        "results": results,
        "errors": errors,
    }
    for name in (f"benchmark_{stamp}.json", "benchmark_latest.json"):
        (out_dir / name).write_text(
            json.dumps(report, ensure_ascii=False, indent=2, default=str), encoding="utf-8"
        )
    print(f"Wrote {out_dir / 'benchmark_latest.json'} (errors={len(errors)})")


if __name__ == "__main__":
    main()
