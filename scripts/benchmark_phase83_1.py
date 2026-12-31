"""Phase 8.3.1 performance profiling: cold/warm local tools, quick query, HTTP endpoints.

All timings are real measurements; no synthetic waits. Real Agent CLI timings are recorded
separately in docs/acceptance/phase8_3_1_ai_acceptance.json and summarized in PHASE8_3_1_PERFORMANCE.md.
Never writes production data/assistant DBs (temporary runtime dir; read-only paper access).

Run: uv run python scripts/benchmark_phase83_1.py [--mode FORWARD_PAPER|DEMO] [--json]
"""

from __future__ import annotations

import argparse
import json
import tempfile
import time
from pathlib import Path
from typing import Any


def _pct(vals: list[float], p: float) -> float | None:
    if not vals:
        return None
    s = sorted(vals)
    if len(s) == 1:
        return round(s[0], 2)
    idx = min(len(s) - 1, max(0, int(round((p / 100.0) * (len(s) - 1)))))
    return round(s[idx], 2)


def _stats(vals: list[float]) -> dict[str, Any]:
    return {"n": len(vals), "p50_ms": _pct(vals, 50), "p95_ms": _pct(vals, 95), "min_ms": round(min(vals), 2) if vals else None, "max_ms": round(max(vals), 2) if vals else None}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--artifacts-dir", default=None)
    ap.add_argument("--mode", default="FORWARD_PAPER")
    ap.add_argument("--samples", type=int, default=5)
    ap.add_argument("--http", action="store_true", help="Also measure in-process HTTP GET latency via TestClient")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--output", default="")
    args = ap.parse_args()

    from quantlab.assistant.service import AssistantService
    from quantlab.config import Settings
    from quantlab.web.config import WebConfig

    settings = Settings(data_dir=Path(args.data_dir) if args.data_dir else None, artifacts_dir=Path(args.artifacts_dir) if args.artifacts_dir else None)
    tmp = Path(tempfile.mkdtemp(prefix="ql_bench831_"))
    cfg = WebConfig(settings=settings, default_mode=args.mode, runtime_dir=tmp)
    t0 = time.perf_counter()
    svc = AssistantService(cfg, runtime_dir=tmp)
    svc.ensure_initialized()
    init_ms = round((time.perf_counter() - t0) * 1000, 2)
    wctx = svc.wctx(args.mode)
    results: dict[str, Any] = {"schema": "quantlab.phase8_3_1_performance.v1", "mode": args.mode, "samples_per_case": args.samples, "service_init_ms": init_ms}

    # quick query cold/warm
    qq_queries = ["有多少个账户？", "当前最新交易日是哪天？", "总资产是多少？"]
    qq_rows = []
    for q in qq_queries:
        vals = []
        for _ in range(args.samples):
            t = time.perf_counter()
            r = svc.quick_query(q, mode=args.mode)
            vals.append(round((time.perf_counter() - t) * 1000, 2))
        qq_rows.append({"query": q, "matched": bool(r.get("matched")), **_stats(vals)})
    results["quick_query"] = qq_rows

    # tool latency: cold (fresh cache) vs warm (same data version/context)
    tool_cases = [
        ("get_account_summary", {}),
        ("compare_accounts", {}),
        ("get_account_attribution", {"account_id": "P005", "date": "2026-12-30"}),
        ("get_forward_summary", {}),
        ("list_factors", {"limit": 5}),
    ]
    tool_rows = []
    for name, tool_args in tool_cases:
        cold_vals: list[float] = []
        warm_vals: list[float] = []
        ok = True
        cache_hits = 0
        for _ in range(args.samples):
            # cold: clear in-memory tool + workspace caches (real cold compute; OS page cache remains warm)
            with svc.tools._cache_lock:
                svc.tools._cache.clear()
            svc.cache.clear()
            t = time.perf_counter()
            r = svc.tools.execute(name, tool_args, svc=svc, wctx=wctx, session_id="bench831")
            cold_vals.append(round((time.perf_counter() - t) * 1000, 2))
            ok = ok and bool(r.get("ok"))
            t = time.perf_counter()
            r2 = svc.tools.execute(name, tool_args, svc=svc, wctx=wctx, session_id="bench831")
            warm_vals.append(round((time.perf_counter() - t) * 1000, 2))
            ok = ok and bool(r2.get("ok"))
            cache_hits += int(bool(r2.get("cache_hit")))
        tool_rows.append({"tool": name, "ok": ok, "cold": _stats(cold_vals), "warm": _stats(warm_vals), "warm_cache_hits": cache_hits})
    results["tools"] = tool_rows

    http_rows: list[dict[str, Any]] = []
    if args.http:
        from fastapi.testclient import TestClient

        from quantlab.web.app import create_app

        try:
            app = create_app(cfg)
            with TestClient(app, raise_server_exceptions=False) as client:
                headers = {"X-QuantLab-Mode": args.mode}
                paths = []
                if args.mode == "FORWARD_PAPER":
                    paths = [
                        "/api/v1/overview?range=ALL",
                        "/api/v1/accounts",
                        "/api/v1/accounts/P005",
                        "/api/v1/attribution?account_id=P005&date=2026-12-30",
                        "/api/v1/benchmark-check?date=2026-12-30",
                        "/api/v1/execution-audit?date=2026-12-30",
                    ]
                else:
                    paths = ["/api/v1/overview?range=ALL", "/api/v1/accounts", "/api/v1/accounts/D001", "/api/v1/attribution?account_id=D001"]
                for p in paths:
                    vals = []
                    status = None
                    for _ in range(args.samples):
                        t = time.perf_counter()
                        r = client.get(p, headers=headers)
                        vals.append(round((time.perf_counter() - t) * 1000, 2))
                        status = r.status_code
                    http_rows.append({"path": p, "status": status, **_stats(vals), "failure_rate": 0.0 if status == 200 else 1.0})
        except Exception as exc:  # noqa: BLE001
            results["http_error"] = f"{type(exc).__name__}: {exc}"
    results["http"] = http_rows
    results["note"] = f"Local measurement; cold = cleared in-memory tool + workspace caches (OS page cache still warm; first process request includes imports/parsing), warm = same data_version cached result; model/CLI latency is external and measured separately in real AI acceptance; small samples (n={args.samples}) limit p95 interpretation."
    svc.shutdown()
    out = json.dumps(results, ensure_ascii=False, indent=2, default=str)
    if args.output:
        Path(args.output).parent.mkdir(parents=True, exist_ok=True)
        Path(args.output).write_text(out + "\n", encoding="utf-8")
    if args.json:
        print(out)
    else:
        print(f"mode={args.mode} init={init_ms}ms")
        for t in results["quick_query"]:
            print(f"  quick_query {t['query']} matched={t['matched']} p50={t['p50_ms']}ms p95={t['p95_ms']}ms")
        for t in results["tools"]:
            print(f"  tool {t['tool']} ok={t['ok']} cold_p50={t['cold']['p50_ms']}ms cold_p95={t['cold']['p95_ms']}ms warm_p50={t['warm']['p50_ms']}ms warm_p95={t['warm']['p95_ms']}ms hits={t['warm_cache_hits']}")
        for h in results["http"]:
            print(f"  http {h['path']} status={h['status']} p50={h['p50_ms']}ms p95={h['p95_ms']}ms")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
