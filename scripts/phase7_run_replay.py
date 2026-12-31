"""Run isolated real-data historical replay + optional engine comparison (HISTORICAL_REPLAY only)."""
from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from quantlab.config import Settings  # noqa: E402
from quantlab.paper.replay import (  # noqa: E402
    compare_replay_with_engine,
    resume_replay,
    run_replay,
)
from quantlab.storage.store import DataStore  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--label", required=True)
    ap.add_argument("--days", type=int, default=60)
    ap.add_argument("--end", default="2026-12-29")
    ap.add_argument("--compare", action="store_true")
    ap.add_argument("--strategy", default="low_amount_top30")
    ap.add_argument("--broker-model", default="THEORETICAL_OPEN")
    ap.add_argument("--compute-signals", action="store_true", default=True)
    ap.add_argument("--resume", action="store_true")
    args = ap.parse_args()
    store = DataStore(Settings())
    cal = sorted(d for d in store.read_dataset("trade_calendar")["trade_date"].to_list() if isinstance(d, dt.date))
    end = dt.date.fromisoformat(args.end)
    days = [d for d in cal if d <= end]
    if len(days) < args.days:
        raise SystemExit(f"not enough trading days: {len(days)}")
    start = days[-args.days]
    t0 = time.time()
    if args.resume:
        print(f"[{args.label}] resuming interrupted replay to {end}", flush=True)
        summary = resume_replay(store, label=args.label, end=end)
    else:
        print(f"[{args.label}] replay {start}..{end} ({args.days} trading days) broker={args.broker_model}", flush=True)
        summary = run_replay(store, start=start, end=end, label=args.label, broker_model=args.broker_model, compute_signals=args.compute_signals)
    print(f"[{args.label}] done in {time.time()-t0:.1f}s statuses={summary['day_status_counts']} orders={summary['ordering_counts']}", flush=True)
    out = {"label": args.label, "start": summary["start"], "end": summary["end"], "n_trading_days": summary["n_trading_days"],
           "day_status_counts": summary["day_status_counts"], "ordering_counts": summary["ordering_counts"],
           "performance": {k: {kk: vv for kk, vv in v.items() if kk != "nav_history"} for k, v in summary["performance"].items()},
           "db_path": summary["db_path"], "summary_hash": summary["summary_hash"]}
    if args.compare:
        t1 = time.time()
        cmp_res = compare_replay_with_engine(store, summary, strategy_id=args.strategy, run_engine=True)
        out["comparison"] = cmp_res["summary"]
        out["comparison_path"] = str(Path(summary["db_path"]).parent / f"comparison_{args.strategy}.json")
        print(f"[{args.label}] compare done in {time.time()-t1:.1f}s summary={json.dumps(cmp_res['summary'], default=str)[:1200]}", flush=True)
    print(json.dumps(out, indent=2, default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
