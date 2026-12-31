"""Phase 8.3.2 real Web AI Assistant acceptance: 10 questions through the live isolated
HTTP server and the real Claude Code adapter (QuantLab tool gateway).

The server must be an ISOLATED instance (e.g. 127.0.0.1:8790) reading production data
READ-ONLY copies.  This script never writes production databases, never uses a mock
runtime, and never hardcodes answers.  Results are sanitized before writing.

Run:
  uv run python scripts/phase83_2_ai_acceptance.py \
      --base-url http://127.0.0.1:8790 \
      --out-json docs/acceptance/phase8_3_2_ai_acceptance.json \
      --out-md docs/acceptance/phase8_3_2_ai_acceptance.md
"""

from __future__ import annotations

import argparse
import datetime as dt
import http.cookiejar
import json
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

QUESTIONS = [
    ("q1_runtime_version", "当前 QuantLab 实际运行的版本是什么？与 Git HEAD 是否一致？"),
    ("q2_dec31_settlement_version", "12月31日模拟账户实际使用哪个版本结算？"),
    ("q3_csi500_original_vs_correct", "为什么12月31日中证500的原始累计收益与正确累计收益不同？"),
    ("q4_two_day_portfolio_vs_csi500", "七个模拟账户两日累计收益是多少？跑赢中证500了吗？"),
    ("q5_unattended_automation", "当前系统是否已经实现无人值守自动运行？"),
    ("q6_forward_predictions_tracks", "当前有多少真实前向预测？请区分连续账户和每日因子观察。"),
    ("q7_dec31_observation_evaluation", "12月31日冻结的观察什么时候可以进行评估？"),
    ("q8_data_trust_issues", "当前还有哪些影响研究可信度的数据问题？"),
    ("q9_no_market_data_tomorrow", "如果明天没有行情数据，系统会如何处理？"),
    ("q10_restart_or_manual_intervention", "当前系统有哪些组件需要重启或人工干预？"),
]

TERMINAL = {"COMPLETED", "FAILED", "CANCELLED", "INTERRUPTED", "IDLE", "ERROR"}



TICKER_RE = re.compile(r"(?<![0-9A-Za-z.])\d{6}(?![0-9A-Za-z])")
PREFIXED_TICKER_RE = re.compile(r"(?i)(?<![0-9A-Za-z])(?:sh|sz|bj)\d{6}(?![0-9A-Za-z])")


def redact_tickers(text: str) -> str:
    """Redact standalone 6-digit security/index codes (no raw tickers in committed evidence).

    Digits inside longer tokens are never ticker codes and are preserved:
    decimal fractions (1.000000), ISO fractional seconds and timestamps
    (2026-12-31T15:15:46.123456Z), git SHAs / tool-call ids (hex) and data
    versions. Prefixed forms (sh/sz/bj + 6 digits) are redacted as a whole.
    """
    text = PREFIXED_TICKER_RE.sub("[REDACTED_SYMBOL]", text)
    return TICKER_RE.sub("[REDACTED_SYMBOL]", text)


class LocalClient:
    def __init__(self, base_url: str):
        self.base = base_url.rstrip("/")
        self.jar = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf: str | None = None

    def bootstrap(self) -> dict[str, Any]:
        req = urllib.request.Request(self.base + "/api/v1/auth/bootstrap", headers={"Accept": "application/json"})
        with self.opener.open(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        self.csrf = data.get("csrf_token")
        return data

    def request(self, method: str, path: str, body: dict[str, Any] | None = None, *, timeout: float = 30.0) -> tuple[int, Any]:
        headers = {"Accept": "application/json"}
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        if method.upper() not in ("GET", "HEAD", "OPTIONS"):
            headers["X-QuantLab-CSRF"] = self.csrf or ""
            headers["X-QuantLab-Mode"] = "FORWARD_PAPER"
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method.upper())
        try:
            with self.opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return resp.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as exc:
            raw = exc.read().decode("utf-8", errors="replace")
            try:
                return exc.code, json.loads(raw)
            except Exception:  # noqa: BLE001
                return exc.code, raw


def _sanitize_obj(obj: Any, scrub: Any) -> Any:
    if isinstance(obj, dict):
        return {str(k): _sanitize_obj(v, scrub) for k, v in obj.items() if k not in ("payload_path", "cross_section_path", "path", "absolute_path", "missing_symbols")}
    if isinstance(obj, list):
        return [_sanitize_obj(x, scrub) for x in obj]
    if isinstance(obj, str):
        return redact_tickers(scrub(obj))
    return obj



def _resanitize_existing(out_json: Path, out_md: Path, scrub: Any) -> dict[str, Any]:
    data = json.loads(out_json.read_text(encoding="utf-8"))
    records = []
    for r in data.get("questions") or []:
        r2 = dict(r)
        if isinstance(r2.get("answer"), str):
            r2["answer"] = redact_tickers(scrub(r2["answer"]))
        if isinstance(r2.get("tool_calls"), list):
            r2["tool_calls"] = _sanitize_obj(r2["tool_calls"], scrub)
        if isinstance(r2.get("send_error"), str):
            r2["send_error"] = redact_tickers(scrub(r2["send_error"]))
        r2.pop("answer_raw", None)
        records.append(r2)
    data["questions"] = records
    data.setdefault("summary", {})["sanitized_symbols_redacted"] = True
    note = str(data.get("note") or "")
    if "6-digit security/index codes redacted" not in note:
        data["note"] = (note + " 6-digit security/index codes (including index codes) are redacted as [REDACTED_SYMBOL]; aggregate counts and dates are preserved.").strip()
    out_json.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    write_markdown(out_md, data, base_url=str(data.get("base_url") or ""), runtime=str(data.get("runtime") or ""))
    return data


def write_markdown(out_md: Path, data: dict[str, Any], *, base_url: str, runtime: str) -> None:
    summary = data.get("summary") or {}
    md = [
        "# Phase 8.3.2 Real AI Assistant Acceptance (live isolated server, real Claude Code)",
        "",
        f"- Generated: {data.get('generated_at')}",
        f"- Server: `{base_url}` (isolated deployment, production data copied read-only)",
        f"- Runtime: `{runtime}` (real adapter; no mock)",
        f"- Questions: {summary.get('n_questions')} · answered {summary.get('n_answered')} · with tool calls {summary.get('n_with_tool_calls')} · total tool calls {summary.get('total_tool_calls')}",
        "- Redaction: 6-digit security/index codes are replaced with `[REDACTED_SYMBOL]` in answers and tool records; aggregate counts, dates and account ids (P/B/D) preserved.",
        "- Answers are recorded verbatim (except secret/path/ticker redaction) — never hardcoded; each question created a fresh session.",
        "",
    ]
    for r in data.get("questions") or []:
        md += [
            f"## {r.get('key')} — {r.get('question')}",
            "",
            f"- status: `{r.get('status')}` · elapsed: {r.get('elapsed_s')}s · tool calls: {r.get('n_tool_calls')} · session: `{r.get('session_id')}`",
            "",
            (r.get("answer") or "_No answer recorded_"),
            "",
            "Tools used: " + (", ".join(f"`{t.get('tool_name')}`" for t in (r.get("tool_calls") or [])) or "—"),
            "",
        ]
    out_md.parent.mkdir(parents=True, exist_ok=True)
    out_md.write_text("\n".join(md) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base-url", default="http://127.0.0.1:8790")
    ap.add_argument("--runtime", default="claude_code")
    ap.add_argument("--out-json", default="docs/acceptance/phase8_3_2_ai_acceptance.json")
    ap.add_argument("--out-md", default="docs/acceptance/phase8_3_2_ai_acceptance.md")
    ap.add_argument("--timeout-s", type=float, default=300.0)
    ap.add_argument("--only", default="")
    ap.add_argument("--resanitize-existing", action="store_true", help="Rewrite existing output JSON/MD with secret/path/ticker redaction (no LLM calls).")
    args = ap.parse_args()

    from quantlab.assistant.security import scrub_secrets

    if args.resanitize_existing:
        data = _resanitize_existing(Path(args.out_json), Path(args.out_md), scrub_secrets)
        print(json.dumps({"resanitized": True, "n_questions": len(data.get("questions") or []), "out_json": args.out_json, "out_md": args.out_md}))
        return 0

    client = LocalClient(args.base_url)
    boot = client.bootstrap()
    agents = {a.get("runtime_id"): a for a in (boot.get("agents") or [])}
    if not (agents.get(args.runtime) or {}).get("available"):
        raise SystemExit(f"runtime {args.runtime} unavailable on {args.base_url}: {agents.get(args.runtime)}")
    only = {x.strip() for x in args.only.split(",") if x.strip()}
    records: list[dict[str, Any]] = []
    started_at = dt.datetime.now(dt.UTC).isoformat().replace("+00:00", "Z")
    for key, question in QUESTIONS:
        if only and key not in only:
            continue
        t0 = time.time()
        code, created = client.request("POST", "/api/v1/assistant/sessions", {"title": f"Phase 8.3.2 acceptance {key}", "agent_runtime": args.runtime, "mode": "FORWARD_PAPER"})
        if code != 200 or not isinstance(created, dict) or not created.get("session"):
            records.append({"key": key, "question": question, "status": "SESSION_CREATE_FAILED", "http_status": code, "error": str(created)[:300]})
            print(f"FAIL {key} create http={code}", flush=True)
            continue
        sid = created["session"]["session_id"]
        t_req = time.time()
        code, sent = client.request("POST", f"/api/v1/assistant/sessions/{sid}/messages", {"content": question})
        t_ack = time.time()
        deadline = time.time() + args.timeout_s
        session: dict[str, Any] = {}
        while time.time() < deadline:
            _, detail = client.request("GET", f"/api/v1/assistant/sessions/{sid}")
            session = (detail or {}).get("session") if isinstance(detail, dict) else {}
            st = str((session or {}).get("status") or "")
            active = (session or {}).get("active_turn_id")
            if st in TERMINAL and not active:
                break
            if st not in ("CREATED", "INITIALIZING", "RUNNING", "WAITING_FOR_TOOL", "WAITING_FOR_USER", "CANCELLING") and not active:
                break
            time.sleep(0.6)
        _, msg_res = client.request("GET", f"/api/v1/assistant/sessions/{sid}/messages")
        msgs = (msg_res or {}).get("messages") or []
        answer = ""
        for m in reversed(msgs):
            if m.get("role") == "assistant" and (m.get("content") or "").strip():
                answer = m.get("content") or ""
                break
        _, tc_res = client.request("GET", f"/api/v1/assistant/sessions/{sid}/tool-calls?limit=100")
        raw_tcs = (tc_res or {}).get("tool_calls") or (tc_res or {}).get("items") or []
        tool_records = []
        for t in raw_tcs:
            tool_records.append({
                "tool_call_id": t.get("tool_call_id") or t.get("id"),
                "tool_name": t.get("tool_name") or t.get("tool"),
                "status": t.get("status"),
                "permission_level": t.get("permission_level"),
                "duration_ms": t.get("duration_ms"),
                "cache_hit": bool(((t.get("result") or {}) if isinstance(t.get("result"), dict) else {}).get("cache_hit")),
                "arguments": _sanitize_obj(t.get("arguments"), scrub_secrets),
                "summary": redact_tickers(scrub_secrets(str(t.get("summary") or "")))[:900],
            })
        meta = (session or {}).get("meta") or {}
        last_turn = meta.get("last_turn") or {}
        answer_clean = redact_tickers(scrub_secrets(answer))
        records.append({
            "key": key,
            "question": question,
            "session_id": sid,
            "runtime": args.runtime,
            "http_status_send": code,
            "status": (session or {}).get("status"),
            "elapsed_s": round(time.time() - t0, 2),
            "first_response_latency_s": round(t_ack - t_req, 3),
            "answer": answer_clean,
            "tool_calls": tool_records,
            "n_tool_calls": len(tool_records),
            "timings": _sanitize_obj(last_turn.get("timings"), scrub_secrets),
            "usage": last_turn.get("usage"),
            "error": last_turn.get("error_code"),
            "send_error": (sent or {}).get("error") if isinstance(sent, dict) and code != 200 else None,
        })
        print(f"DONE {key} status={(session or {}).get('status')} elapsed={round(time.time() - t0, 1)}s tools={len(tool_records)} answer_len={len(answer)}", flush=True)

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
            by_key[r["key"]] = r
        order = [k for k, _ in QUESTIONS]
        records = sorted([by_key[k] for k in order if k in by_key], key=lambda r: order.index(r["key"]))
    out = {
        "schema": "quantlab.phase8_3_2_ai_acceptance.v1",
        "generated_at": prev_generated,
        "base_url": args.base_url,
        "runtime": args.runtime,
        "data_mode": "FORWARD_PAPER",
        "isolated_server": True,
        "read_only_production_data": True,
        "uses_mock": False,
        "questions": records,
        "summary": {
            "n_questions": len(records),
            "n_with_tool_calls": sum(1 for r in records if r.get("tool_calls")),
            "n_answered": sum(1 for r in records if (r.get("answer") or "").strip() and r.get("status") not in ("FAILED", "SESSION_CREATE_FAILED")),
            "total_tool_calls": sum(len(r.get("tool_calls") or []) for r in records),
            "median_elapsed_s": (sorted(r.get("elapsed_s", 0.0) for r in records)[len(records) // 2] if records else None),
            "runtime": args.runtime,
            "note": "real Claude Code runtime via live isolated HTTP server + QuantLab tool gateway; no hardcoded answers; answers are model output and may contain mistakes — recorded verbatim (sanitized)",
        },
        "note": "Sanitized acceptance evidence. Historical 2016-2025 research is EXPLORATORY; production data was copied and read-only; no broker/live orders; no production DB writes.",
    }
    out_json_p = Path(args.out_json)
    out_json_p.parent.mkdir(parents=True, exist_ok=True)
    out_json_p.write_text(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True, default=str) + "\n", encoding="utf-8")
    # markdown
    write_markdown(Path(args.out_md), out, base_url=args.base_url, runtime=args.runtime)
    print(json.dumps(out["summary"], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
