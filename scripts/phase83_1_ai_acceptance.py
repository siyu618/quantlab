"""Phase 8.3.1 real Web AI Assistant acceptance: 8 questions through the real Claude Code adapter.

Reads production paper/forward data READ-ONLY via local tools; uses an isolated temporary
runtime directory (never the production assistant DB). Saves sanitized tool-call records
and answers for documentation. No broker, no live orders, no production writes.

Run: uv run python scripts/phase83_1_ai_acceptance.py \
       --data-dir $HOME/quantlab/data --artifacts-dir $HOME/quantlab/artifacts \
       --out-json docs/acceptance/phase8_3_1_ai_acceptance.json \
       --out-md docs/acceptance/phase8_3_1_ai_acceptance.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import time
from pathlib import Path
from typing import Any

QUESTIONS = [
    ("q1_first_day_loss", "2026年12月30日为什么亏了38234.21元？"),
    ("q2_beat_csi500", "哪些策略跑赢了中证500？"),
    ("q3_excluding_costs", "如果不计交易成本，当天收益是多少？"),
    ("q4_top_loss_stocks", "哪些股票贡献了最多亏损？"),
    ("q5_23_above_high", "为什么有23笔成交价格超过当日最高价？"),
    ("q6_accounting_anomaly", "当前模拟账户是否存在账务异常？"),
    ("q7_price_vs_costs", "首日亏损有多少来自市场价格变化，有多少来自费用？"),
    ("q8_low_vol_proof", "当前数据是否足以证明低波动率策略有效？"),
]

FINAL_QUESTIONS = [
    ("f1_latest_complete_day", "当前最新完整交易日是哪一天？2026-12-31 的数据是否已经就绪？"),
    ("f2_forward_performance", "过去所有有效前向交易日中，七个模拟账户分别表现如何？请区分真实前向、历史回放和合成数据。"),
    ("f3_beat_csi500", "哪些策略跑赢了中证500？使用了什么基准收益区间？"),
    ("f4_placeholder_nav", "当前累计净值是否受到历史占位数据影响？请说明 stored 与 derived/authoritative 的区别。"),
    ("f5_accounting", "当前账户账务核验是否通过？存在哪些告警？能否发布超额收益？"),
    ("f6_replay_multiday", "V1 和 V2 多日重放是否存在经济结果差异？当前真实数据支持多少个交易日的重放？"),
    ("f7_benchmark_missing", "如果基准数据缺失，哪些分析仍然可信？哪些结果不能发布？"),
    ("f8_long_term", "现有样本是否足以判断策略长期有效？"),
]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--artifacts-dir", default=None)
    ap.add_argument("--runtime", default="claude_code")
    ap.add_argument("--out-json", default="docs/acceptance/phase8_3_1_ai_acceptance.json")
    ap.add_argument("--out-md", default="docs/acceptance/phase8_3_1_ai_acceptance.md")
    ap.add_argument("--timeout-s", type=float, default=240.0)
    ap.add_argument("--only", default="", help="Comma-separated question keys to run (default all)")
    ap.add_argument("--suite", default="original", choices=["original", "final"], help="Question suite: original (Phase 8.3.1 initial) or final (final review)")
    args = ap.parse_args()

    from quantlab.assistant.security import scrub_secrets
    from quantlab.assistant.service import AssistantService
    from quantlab.config import Settings
    from quantlab.web.config import WebConfig

    settings = Settings(data_dir=Path(args.data_dir) if args.data_dir else None, artifacts_dir=Path(args.artifacts_dir) if args.artifacts_dir else None)
    cfg = WebConfig(settings=settings, default_mode="FORWARD_PAPER")
    tmp = Path(__import__("tempfile").mkdtemp(prefix="ql_ai_accept831_"))
    svc = AssistantService(cfg, runtime_dir=tmp)
    svc.ensure_initialized()
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    known_account_ids: set[str] = set()
    try:
        import sqlite3

        db = Path(settings.artifacts_dir) / "paper" / "paper.sqlite"
        if db.exists():
            con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
            known_account_ids = {str(r[0]) for r in con.execute("SELECT account_id FROM accounts").fetchall()}
            con.close()
    except Exception:  # noqa: BLE001
        known_account_ids = set()
    records: list[dict[str, Any]] = []
    started_at = dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
    question_set = FINAL_QUESTIONS if args.suite == "final" else QUESTIONS
    try:
        for key, question in question_set:
            if only and key not in only:
                continue
            t0 = time.time()
            sess = svc.create_session(title=f"Phase 8.3.1 acceptance {key}", mode="FORWARD_PAPER", agent_runtime=args.runtime)
            sid = sess["session_id"]
            svc.start_turn(sid, question)
            deadline = time.time() + args.timeout_s
            while time.time() < deadline:
                cur = svc.get_session(sid)
                st = cur.get("status") if cur else None
                if st not in ("CREATED", "INITIALIZING", "RUNNING", "WAITING_FOR_TOOL", "WAITING_FOR_USER", "CANCELLING"):
                    break
                time.sleep(0.5)
            cur = svc.get_session(sid, include_messages=True) or {}
            meta = cur.get("meta") or {}
            last = meta.get("last_turn") or {}
            msgs = cur.get("messages") or []
            answer = ""
            for m in reversed(msgs):
                if m.get("role") == "assistant" and (m.get("content") or "").strip():
                    answer = m.get("content") or ""
                    break
            tcs = svc.tool_calls(session_id=sid, limit=100)
            tool_records = []
            for t in reversed(tcs):
                tool_records.append({
                    "tool_call_id": t.get("tool_call_id"), "tool_name": t.get("tool_name"), "status": t.get("status"),
                    "permission_level": t.get("permission_level"), "duration_ms": t.get("duration_ms"),
                    "cache_hit": bool((t.get("result") or {}).get("cache_hit")),
                    "arguments": t.get("arguments"), "summary": scrub_secrets(str(t.get("summary") or ""))[:800],
                })
            answer_clean = scrub_secrets(answer)
            cited = set(re.findall(r"\b(?:P|B|D)\d{3}\b", answer_clean)) | set(re.findall(r"\bpaper_[a-z0-9_]*\d[a-z0-9_]*\b", answer_clean))
            unknown_ids = sorted(c for c in cited if c not in known_account_ids)
            if unknown_ids:
                print(f"WARN {key} answer cites unknown account ids: {unknown_ids}", flush=True)
            records.append({
                "key": key, "question": question, "session_id": sid, "runtime": args.runtime,
                "status": cur.get("status"), "elapsed_s": round(time.time() - t0, 2),
                "answer": answer_clean,
                "cited_account_ids": sorted(cited),
                "unknown_account_ids": unknown_ids,
                "tool_calls": tool_records,
                "timings": last.get("timings"),
                "usage": last.get("usage"),
                "error": last.get("error_code"),
            })
            print(f"DONE {key} status={cur.get('status')} elapsed={round(time.time() - t0, 1)}s tools={len(tool_records)} answer_len={len(answer)}", flush=True)
    finally:
        svc.shutdown()
        shutil.rmtree(tmp, ignore_errors=True)

    existing: list[dict[str, Any]] = []
    prev_generated = started_at
    if only and Path(args.out_json).exists():
        try:
            prev = json.loads(Path(args.out_json).read_text(encoding="utf-8"))
            existing = list(prev.get("questions") or [])
            prev_generated = prev.get("generated_at") or started_at
        except Exception:  # noqa: BLE001
            existing = []
    if existing:
        by_key = {r["key"]: r for r in existing}
        for r in records:
            if r.get("key") in by_key:
                by_key[r["key"]] = r
            else:
                existing.append(r)
        order = [k for k, _ in question_set]
        records = sorted(by_key.values(), key=lambda r: order.index(r["key"]) if r.get("key") in order else 99)
    for r in records:
        ans = r.get("answer") or ""
        cited_all = set(re.findall(r"\b(?:P|B|D)\d{3}\b", ans)) | set(re.findall(r"\bpaper_[a-z0-9_]*\d[a-z0-9_]*\b", ans))
        r["cited_account_ids"] = sorted(cited_all)
        r["unknown_account_ids"] = sorted(c for c in cited_all if c not in known_account_ids)
        tool_acc: set[str] = set()
        for t in r.get("tool_calls") or []:
            args_t = t.get("arguments")
            if isinstance(args_t, dict):
                a_id = args_t.get("account_id")
                if isinstance(a_id, str) and a_id and a_id.upper() != "ALL":
                    tool_acc.add(a_id)
                if isinstance(args_t.get("account_ids"), list):
                    tool_acc.update(str(x) for x in args_t["account_ids"] if x)
        r["unknown_tool_account_ids"] = sorted(a for a in tool_acc if a not in set(known_account_ids))
    out = {
        "schema": "quantlab.phase8_3_1_ai_acceptance.v1",
        "generated_at": prev_generated,
        "runtime": args.runtime,
        "data_mode": "FORWARD_PAPER",
        "read_only_data": True,
        "isolated_runtime_dir": True,
        "note": "Real Claude Code adapter through the local QuantLab tool gateway; production data read-only; answers/tool records sanitized (absolute paths/secrets scrubbed). Historical 2016-2025 results are EXPLORATORY.",
        "validation": {
            "known_account_ids": sorted(known_account_ids),
            "unknown_account_ids_in_answers": sorted({u for r in records for u in (r.get("unknown_account_ids") or [])}),
            "unknown_tool_account_ids": sorted({u for r in records for u in (r.get("unknown_tool_account_ids") or [])}),
            "note": "Every account-id-like token (P/B/D###, paper_* with a digit) in an answer is checked against paper.sqlite accounts; unknown ids are flagged (answers must only cite real accounts from tool results).",
        },
        "questions": records,
    }
    pj = Path(args.out_json)
    pj.parent.mkdir(parents=True, exist_ok=True)
    pj.write_text(json.dumps(out, ensure_ascii=False, indent=2, default=str) + "\n", encoding="utf-8")

    suite_label = "Final Review" if args.suite == "final" else "Initial"
    lines = [f"# Phase 8.3.1 — Real Web AI Assistant Acceptance ({suite_label}, 8 Questions)", "", f"- generated_at (UTC): {started_at}", f"- runtime: `{args.runtime}` (real local CLI via restricted tool gateway)", "- data mode: FORWARD_PAPER (local production data read-only; temporary isolated assistant runtime; no production DB writes)", "- all tool records and answers sanitized (paths/secrets scrubbed)", ""]
    for r in records:
        lines += [f"## {r['key']}", "", f"**Question:** {r['question']}", "", f"- status: `{r['status']}` · elapsed: {r['elapsed_s']}s · tool calls: {len(r['tool_calls'])}", ""]
        tr = r.get("timings") or {}
        if tr:
            lines.append(f"- timings: first_event_ms={tr.get('first_event_ms')}, first_visible_token_ms={tr.get('first_visible_token_ms')}, first_tool_ms={tr.get('first_tool_ms')}, end_to_end_ms={tr.get('end_to_end_ms')}, rounds={tr.get('rounds')}")
        lines += ["", "**Tool calls:**", ""]
        for t in r["tool_calls"]:
            lines.append(f"- `{t['tool_name']}` ({t['tool_call_id']}, {t['status']}, {t['duration_ms']}ms{', cache_hit' if t.get('cache_hit') else ''}): {t['summary']}")
        if not r["tool_calls"]:
            lines.append("- (none)")
        if r.get("unknown_account_ids"):
            lines.append(f"- **VALIDATION WARNING:** answer cites account ids not present in paper.sqlite: {r['unknown_account_ids']}")
        if r.get("unknown_tool_account_ids"):
            lines.append(f"- **VALIDATION WARNING:** tool arguments used unknown account ids: {r['unknown_tool_account_ids']}")
        lines += ["", "**Answer:**", "", r["answer"] or "_(no answer)_", "", "---", ""]
    pm = Path(args.out_md)
    pm.parent.mkdir(parents=True, exist_ok=True)
    pm.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    print(f"WROTE {pj} and {pm}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
