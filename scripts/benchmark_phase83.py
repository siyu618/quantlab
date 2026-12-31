"""Phase 8.3 performance measurement: Quick Query, context build, tool latency, import/startup.

Run: uv run python scripts/benchmark_phase83.py [--data-dir DIR] [--artifacts-dir DIR] [--json]
No LLM calls are made here; Agent CLI latency numbers are measured by the real acceptance
runs and recorded in docs/AGENT_PERFORMANCE.md. All timings are real measurements.
"""

from __future__ import annotations

import argparse
import json
import statistics
import tempfile
import time
from pathlib import Path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--artifacts-dir", default=None)
    ap.add_argument("--mode", default="DEMO")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    from quantlab.assistant.service import AssistantService
    from quantlab.config import Settings
    from quantlab.web.config import WebConfig

    settings = Settings(data_dir=Path(args.data_dir) if args.data_dir else None, artifacts_dir=Path(args.artifacts_dir) if args.artifacts_dir else None)
    if args.mode == "FORWARD_PAPER" and not (Path(settings.artifacts_dir) / "paper" / "paper.sqlite").exists():
        args.mode = "DEMO"
    cfg = WebConfig(settings=settings, default_mode=args.mode)
    tmp = Path(tempfile.mkdtemp(prefix="ql_bench83_"))
    t0 = time.perf_counter()
    svc = AssistantService(cfg, runtime_dir=tmp)
    svc.ensure_initialized()
    init_ms = (time.perf_counter() - t0) * 1000.0
    wctx = svc.wctx(args.mode)

    quick_queries = ["有多少个账户？", "当前最新交易日是哪天？", "总资产是多少？"]
    if args.mode == "FORWARD_PAPER":
        quick_queries = ["有多少个账户？", "当前最新交易日是哪天？", "总资产是多少？", "待评估前向预测有多少？"]
    qq_times = []
    qq_results = []
    for q in quick_queries:
        # warm
        svc.quick_query(q, mode=args.mode)
        vals = []
        for _ in range(10):
            t = time.perf_counter()
            r = svc.quick_query(q, mode=args.mode)
            vals.append((time.perf_counter() - t) * 1000.0)
        qq_times.extend(vals)
        qq_results.append({"query": q, "matched": r.get("matched"), "median_ms": round(statistics.median(vals), 2), "max_ms": round(max(vals), 2), "answer": (r.get("answer") or "")[:80]})

    tool_names = ["get_account_summary", "get_forward_summary", "list_factors", "get_data_quality", "get_system_health", "compare_accounts"]
    tool_results = []
    for name in tool_names:
        t = time.perf_counter()
        res = svc.tools.execute(name, {"limit": 5} if name == "list_factors" else ({} if name != "compare_accounts" else {}), svc=svc, wctx=wctx, session_id="bench")
        ms = (time.perf_counter() - t) * 1000.0
        tool_results.append({"tool": name, "ok": bool(res.get("ok")), "ms": round(ms, 2)})

    ctx_times = []
    for spec in ({"context_type": "Overview"}, {"context_type": "Forward"}, {"context_type": "Pipeline"}):
        t = time.perf_counter()
        svc.build_context(mode=args.mode, replay_window=None, context_type=spec["context_type"], entity_id=None, filters=None)
        ctx_times.append((time.perf_counter() - t) * 1000.0)

    usage = __import__("resource").getrusage(__import__("resource").RUSAGE_SELF)
    out = {
        "schema": "quantlab.phase8_3_benchmark.v1",
        "mode": args.mode,
        "data_dir": str(settings.data_dir),
        "artifacts_dir": str(settings.artifacts_dir),
        "service_init_ms": round(init_ms, 2),
        "quick_query": {"n": len(qq_times), "median_ms": round(statistics.median(qq_times), 2), "p95_ms": round(sorted(qq_times)[int(len(qq_times) * 0.95) - 1], 2), "max_ms": round(max(qq_times), 2), "target_ms": 500, "within_target": max(qq_times) < 500, "details": qq_results},
        "tools": tool_results,
        "context_build_ms": {"median": round(statistics.median(ctx_times), 2), "max": round(max(ctx_times), 2)},
        "process_peak_rss_mb": round(usage.ru_maxrss / (1024 * 1024), 1),
        "note": "Local deterministic measurements; Mock/Quick Query do not call any LLM. Real Agent CLI timings are documented separately in docs/AGENT_PERFORMANCE.md.",
    }
    svc.shutdown()
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2))
    else:
        print(f"mode={out['mode']} init={out['service_init_ms']}ms quick_query median={out['quick_query']['median_ms']}ms max={out['quick_query']['max_ms']}ms within<500ms={out['quick_query']['within_target']}")
        for t in tool_results:
            print(f"  tool {t['tool']} ok={t['ok']} {t['ms']}ms")
        print(f"context build median={out['context_build_ms']['median']}ms rss={out['process_peak_rss_mb']}MB")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
