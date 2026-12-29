#!/usr/bin/env python
"""Run the Phase 6.1 delisting alignment diagnostic and write JSON/Markdown evidence."""

from __future__ import annotations

import argparse
import datetime as dt
import json
from pathlib import Path

from quantlab.config import Settings
from quantlab.storage.store import DataStore
from quantlab.timeutil import now_iso
from quantlab.validation.delisting_audit import diagnose_delisting_alignment


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", default="2016-01-01")
    ap.add_argument("--end", default="2025-12-31")
    ap.add_argument("--out", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    settings = Settings()
    store = DataStore(settings)
    store.init()
    res = diagnose_delisting_alignment(
        store,
        start_date=dt.date.fromisoformat(args.start),
        end_date=dt.date.fromisoformat(args.end),
    )
    res["generated_at"] = now_iso()
    root = Path(settings.artifacts_dir) / "research" / "phase6"
    root.mkdir(parents=True, exist_ok=True)
    out = Path(args.out) if args.out else root / "delisting_audit.json"
    out.write_text(json.dumps(res, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    md = out.with_suffix(".md")
    s = res["summary"]
    lines = [
        "# Phase 6.1 Delisting Alignment Diagnostic",
        "",
        f"- Generated: {res['generated_at']}",
        f"- Audit window: {args.start}..{args.end}",
        f"- Raw alignment metric: {res['raw_audit_metric']['aligned_within_30d']}/{res['raw_audit_metric']['denominator_delisted_ge_start']} = {res['raw_audit_metric']['alignment']:.4f} (Phase 5 observed 0.6443)",
        f"- Restricted to delist_date <= window end: {res['raw_audit_metric']['aligned_restricted_to_window']}/{res['raw_audit_metric']['denominator_restricted_to_window']} = {res['raw_audit_metric']['alignment_restricted_to_window']:.4f}",
        "- Classification counts: " + ", ".join(f"{k}={v}" for k, v in s["classification_counts"].items()),
        f"- Non-calendar bar rows excluded: {s['non_calendar_bar_rows_excluded_by_engine']}",
        "",
        "## Run impacts / haircut scenarios",
        "",
    ]
    for rid, imp in res["run_impacts"].items():
        if not imp.get("available"):
            lines.append(f"- {rid}: unavailable ({imp.get('reason')})")
            continue
        lines.append(f"- {rid}: settlement events={imp['settlement_events']}, gross={imp['settlement_gross_cny']:.2f} CNY, realized pnl={imp['baseline_realized_pnl_cny']}, final NAV={imp['baseline_final_nav']}")
        for k, sc in imp["haircut_scenarios"].items():
            lines.append(
                f"  - {k}: proceeds={sc['settlement_proceeds_cny']:.2f}, delta={sc['proceeds_delta_vs_baseline_cny']:.2f}, return impact={sc['return_impact_on_initial_capital']:.4f}, realized pnl={sc['estimated_realized_pnl_cny']}"
            )
    lines += ["", "## Classification notes", "", res["recommendation"], ""]
    md.write_text("\n".join(lines), encoding="utf-8")
    print(json.dumps({"out": str(out), "md": str(md), "raw_alignment": res["raw_audit_metric"]["alignment"], "summary": s}, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
