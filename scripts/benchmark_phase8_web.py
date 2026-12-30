#!/usr/bin/env python3
"""Measure real latency of the running Phase 8 read-only web API (no mocks).

Usage:
    uv run python scripts/benchmark_phase8_web.py --base-url http://127.0.0.1:8787 --runs 20 --json out.json
Records cold (first call) and warm-cache latencies (median / P95 / max) over HTTP,
bypassing any local proxy for loopback.  The first request to each endpoint is the
cold measurement; subsequent runs are warm-cache measurements.
"""

from __future__ import annotations

import argparse
import json
import statistics
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

ENDPOINTS: list[tuple[str, str, str]] = [
    # name, url path, mode header
    ("meta_context", "/api/v1/meta/context", "FORWARD_PAPER"),
    ("overview_forward_3M", "/api/v1/overview?range=3M", "FORWARD_PAPER"),
    ("overview_replay_60d_3M", "/api/v1/overview?range=3M", "HISTORICAL_REPLAY:60d"),
    ("overview_replay_250d_ALL", "/api/v1/overview?range=ALL", "HISTORICAL_REPLAY:250d"),
    ("accounts_replay_60d", "/api/v1/accounts", "HISTORICAL_REPLAY:60d"),
    ("account_detail_replay", "/api/v1/accounts/P001", "HISTORICAL_REPLAY:60d"),
    ("positions_replay_60d", "/api/v1/positions?limit=50", "HISTORICAL_REPLAY:60d"),
    ("orders_replay_60d", "/api/v1/orders?limit=50", "HISTORICAL_REPLAY:60d"),
    ("trades_replay_60d", "/api/v1/trades?limit=50", "HISTORICAL_REPLAY:60d"),
    ("ledger_replay_60d", "/api/v1/ledger?limit=50", "HISTORICAL_REPLAY:60d"),
    ("attribution_replay_60d", "/api/v1/attribution?account_id=P001", "HISTORICAL_REPLAY:60d"),
    ("risk_replay_60d", "/api/v1/risk?latest_only=true", "HISTORICAL_REPLAY:60d"),
    ("forward_summary", "/api/v1/forward", "FORWARD_PAPER"),
    ("forward_observations", "/api/v1/forward/observations?limit=50", "FORWARD_PAPER"),
    ("forward_performance", "/api/v1/forward/performance", "FORWARD_PAPER"),
    ("factors_list_200", "/api/v1/factors?limit=200", "FORWARD_PAPER"),
    ("factor_detail_reversal_20", "/api/v1/factors/reversal_20", "FORWARD_PAPER"),
    ("factors_compare_2", "/api/v1/factors/compare?ids=reversal_20,momentum_20", "FORWARD_PAPER"),
    ("alphas_list", "/api/v1/alphas?limit=100", "FORWARD_PAPER"),
    ("research_summary", "/api/v1/research", "FORWARD_PAPER"),
    ("research_studies", "/api/v1/research/studies?limit=100", "FORWARD_PAPER"),
    ("research_hypotheses", "/api/v1/research/hypotheses?limit=100", "FORWARD_PAPER"),
    ("research_gaps", "/api/v1/research/gaps?limit=100", "FORWARD_PAPER"),
    ("research_memory", "/api/v1/research/memory?limit=100", "FORWARD_PAPER"),
    ("research_ledger", "/api/v1/research/ledger?limit=100", "FORWARD_PAPER"),
    ("experiments_list_200", "/api/v1/experiments?limit=200", "FORWARD_PAPER"),
    ("experiment_compare_2", "/api/v1/experiments/compare?ids=p3_rev20_baseline,pf_reversal_20_20261229T120246Z_e862fe", "FORWARD_PAPER"),
    ("papers_list", "/api/v1/papers", "FORWARD_PAPER"),
    ("paper_detail", "/api/v1/papers/jegadeesh_titman_1993", "FORWARD_PAPER"),
    ("data_overview", "/api/v1/data/overview", "FORWARD_PAPER"),
    ("datasets_list", "/api/v1/datasets", "FORWARD_PAPER"),
    ("datasets_quality", "/api/v1/datasets/quality", "FORWARD_PAPER"),
    ("datasets_gaps", "/api/v1/datasets/gaps?limit=200", "FORWARD_PAPER"),
    ("datasets_versions", "/api/v1/datasets/versions", "FORWARD_PAPER"),
    ("datasets_failures", "/api/v1/datasets/failures", "FORWARD_PAPER"),
    ("provider_latency", "/api/v1/datasets/provider-latency", "FORWARD_PAPER"),
    ("suspension_classification", "/api/v1/datasets/suspension-classification", "FORWARD_PAPER"),
    ("market_stocks_search", "/api/v1/market/stocks?q=平安", "FORWARD_PAPER"),
    ("market_stock_bars_500", "/api/v1/market/stocks/000001/bars?limit=500", "FORWARD_PAPER"),
    ("operations_overview", "/api/v1/operations/overview", "FORWARD_PAPER"),
    ("daily_runs", "/api/v1/operations/daily-runs", "FORWARD_PAPER"),
    ("daily_run_detail", "/api/v1/operations/daily-runs/day_forward_paper_20261229", "FORWARD_PAPER"),
    ("scheduler", "/api/v1/operations/scheduler", "FORWARD_PAPER"),
    ("logs_300", "/api/v1/operations/logs?limit=300", "FORWARD_PAPER"),
    ("health_all", "/api/v1/health", "FORWARD_PAPER"),
    ("backups", "/api/v1/backups", "FORWARD_PAPER"),
    ("parity", "/api/v1/parity", "FORWARD_PAPER"),
    ("search_reversal", "/api/v1/search?q=reversal", "FORWARD_PAPER"),
    ("search_bank", "/api/v1/search?q=银行", "FORWARD_PAPER"),
]

COMPLEX = {"overview_replay_250d_ALL", "experiments_list_200", "factors_list_200", "market_stock_bars_500", "datasets_quality", "research_summary", "research_ledger", "logs_300", "health_all", "data_overview"}


def _get(opener: urllib.request.OpenerDirector, base: str, path: str, mode: str) -> tuple[int, float, dict[str, Any] | None]:
    headers = {"Accept": "application/json"}
    parts = mode.split(":")
    headers["X-QuantLab-Mode"] = parts[0]
    if len(parts) > 1:
        headers["X-QuantLab-Replay-Window"] = parts[1]
    req = urllib.request.Request(base + urllib.parse.quote(path, safe="/?=&:%,"), headers=headers)
    t0 = time.perf_counter()
    try:
        with opener.open(req, timeout=30) as resp:
            body = resp.read()
            elapsed = (time.perf_counter() - t0) * 1000.0
            try:
                data = json.loads(body)
            except Exception:  # noqa: BLE001
                data = None
            return resp.status, elapsed, data
    except urllib.error.HTTPError as exc:
        return exc.code, (time.perf_counter() - t0) * 1000.0, None


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8787")
    ap.add_argument("--runs", type=int, default=20)
    ap.add_argument("--json", dest="json_out", default=None)
    args = ap.parse_args()
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    results = []
    for name, path, mode in ENDPOINTS:
        status, cold, data = _get(opener, args.base_url, path, mode)
        if status != 200:
            results.append({"name": name, "path": path, "mode": mode, "status": status, "error": True})
            continue
        times = []
        for _ in range(args.runs):
            st, ms, _ = _get(opener, args.base_url, path, mode)
            if st != 200:
                break
            times.append(ms)
        times_sorted = sorted(times)
        p95 = times_sorted[max(0, int(round(0.95 * len(times_sorted))) - 1)] if times_sorted else None
        results.append({
            "name": name, "path": path, "mode": mode, "complex": name in COMPLEX,
            "cold_ms": round(cold, 2), "warm_p50_ms": round(statistics.median(times), 2) if times else None,
            "warm_p95_ms": round(p95, 2) if p95 is not None else None,
            "warm_max_ms": round(max(times), 2) if times else None,
            "warm_min_ms": round(min(times), 2) if times else None, "n": len(times),
        })
    cache_stats = None
    st, _, data = _get(opener, args.base_url, "/api/v1/meta/cache", "FORWARD_PAPER")
    if st == 200 and isinstance(data, dict):
        cache_stats = data.get("stats")
    summary = {
        "base_url": args.base_url,
        "runs_per_endpoint": args.runs,
        "n_endpoints": len(results),
        "errors": sum(1 for r in results if r.get("error")),
        "warm_p95_all_max_ms": max((r["warm_p95_ms"] for r in results if r.get("warm_p95_ms") is not None), default=None),
        "warm_p50_all_max_ms": max((r["warm_p50_ms"] for r in results if r.get("warm_p50_ms") is not None), default=None),
        "cold_max_ms": max((r["cold_ms"] for r in results if r.get("cold_ms") is not None), default=None),
        "complex_max_p95_ms": max((r["warm_p95_ms"] for r in results if r.get("complex") and r.get("warm_p95_ms") is not None), default=None),
        "complex_results": [r for r in results if r.get("complex")],
        "cache_stats_after": cache_stats,
        "results": results,
    }
    if args.json_out:
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(summary, fh, ensure_ascii=False, indent=2)
    print(f"endpoints={summary['n_endpoints']} errors={summary['errors']} runs={args.runs}")
    print(f"warm P50 max={summary['warm_p50_all_max_ms']}ms  warm P95 max={summary['warm_p95_all_max_ms']}ms  cold max={summary['cold_max_ms']}ms  complex P95 max={summary['complex_max_p95_ms']}ms")
    for r in sorted(results, key=lambda x: -(x.get("warm_p95_ms") or 0))[:10]:
        print(f"  {r['name']:28s} cold={r.get('cold_ms')} p50={r.get('warm_p50_ms')} p95={r.get('warm_p95_ms')} max={r.get('warm_max_ms')}")
    if cache_stats:
        print("cache:", cache_stats)


if __name__ == "__main__":
    main()
