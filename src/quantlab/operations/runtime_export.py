"""Phase 7.1 sanitized runtime export.

Produces repository-safe preview artifacts under ``docs/runtime/``:

    docs/runtime/latest.{md,json}
    docs/runtime/daily/YYYY-MM-DD.{md,json}
    docs/runtime/forward_summary.json
    docs/runtime/account_summary.json
    docs/runtime/health_summary.json
    docs/runtime/dashboard_preview.png  (dedicated sanitized preview, not a
                                        screenshot of a holdings page)

Field allowlist by default: only explicit aggregate/normalized fields are
written.  No holdings, no unpublished prediction tickers, no target weights,
no raw bars, no secrets/tokens/cookies/env vars, no absolute local paths, no
usernames, no SQLite files, no private broker/asset details.  Sources are read
read-only (SQLite opened with ``mode=ro``); the production runtime is never
written.

Layers are labelled explicitly and never conflated:
``HISTORICAL_REPLAY`` / ``FORWARD_PAPER`` / ``SYNTHETIC_TEST``.

CLI: ``quantlab runtime export|verify|summary|diff``.
"""

from __future__ import annotations

import datetime as dt
import getpass
import json
import re
import shutil
import sqlite3
import tempfile
from pathlib import Path
from typing import Any

from quantlab.operations.health import collect_health
from quantlab.paper.util import CST, atomic_write_text, iso_ts

LAYERS = ("FORWARD_PAPER", "HISTORICAL_REPLAY", "SYNTHETIC_TEST")
REQUIRED_ITEMS = [
    "schema_version", "layer", "data_version", "latest_trading_day", "latest_stock_date", "latest_index_date",
    "data_readiness", "daily_run_status", "daily_run_last_success", "paper_account_count",
    "paper_benchmark_account_count", "paper_aggregate_nav", "paper_account_status_counts",
    "forward_predictions_total", "forward_true_prospective", "forward_backfilled", "forward_invalid",
    "forward_evaluation_records", "forward_valid_realized_returns", "forward_pending",
    "forward_waiting_for_data", "forward_failed", "scheduler_gate", "backup_latest",
    "health_overall", "reconciliation_anomalies",
]
MAX_FILE_BYTES = 350_000
MAX_TOTAL_BYTES = 700_000

BANNED_PATTERNS = [
    ("absolute_path", re.compile(r"/(?:Users|home|private|var|tmp|Volumes|opt)/[^\s\"'<>]+")),
    ("sqlite", re.compile(r"(?i)sqlite")),
    ("secret_keyword", re.compile(r"(?i)(api[_-]?key|secret[_-]?key|password|passwd|cookie|authorization|bearer\s+[A-Za-z0-9._-]+|sk-[A-Za-z0-9]{8,}|AKIA[0-9A-Z]{16})")),
    ("env_assignment", re.compile(r"\b[A-Z][A-Z0-9_]{3,}=[^\s]+")),
    ("email", re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}\.[\w.]{2,64}")),
    ("raw_bar_field", re.compile(r"\"(?:open|high|low|close|volume|amount)\"\s*:")),
    ("holdings_field", re.compile(r"\"(?:positions|holdings|target_weights|target_symbols|target_scores|symbol)\"\s*:")),
    ("ticker_like", re.compile(r"(?<![0-9A-Za-z.])(?:000|001|002|003|300|301|600|601|603|605|688|689|920)\d{3}(?![0-9A-Za-z.])")),
]


def _redact_text(text: str) -> str:
    text = re.sub(r"/(?:Users|home|private|var|tmp|Volumes|opt)/[^\s\"'<>]+", "<redacted_path>", text)
    text = re.sub(r"(?i)\b(api[_-]?key|token|secret|password|cookie)\s*[:=]\s*\S+", r"\1=<redacted>", text)
    return text


def _scan_banned(text: str) -> list[dict[str, str]]:
    hits: list[dict[str, str]] = []
    user = ""
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = ""
    for name, pat in BANNED_PATTERNS:
        for m in pat.finditer(text):
            hits.append({"pattern": name, "match": m.group(0)[:80]})
            if len(hits) >= 20:
                break
    if user and len(user) >= 3 and re.search(rf"(?<![A-Za-z0-9]){re.escape(user)}(?![A-Za-z0-9])", text):
        hits.append({"pattern": "username", "match": "<current_user>"})
    return hits


def _json_strings(obj: Any, out: list[str] | None = None) -> list[str]:
    if out is None:
        out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            out.append(str(k))
            _json_strings(v, out)
    elif isinstance(obj, list):
        for v in obj:
            _json_strings(v, out)
    elif isinstance(obj, str):
        out.append(obj)
    return out


def _scan_banned_file(path: Path) -> list[dict[str, str]]:
    if path.suffix.lower() == ".json":
        try:
            obj = json.loads(path.read_text(encoding="utf-8"))
            text = "\n".join(_json_strings(obj))
        except Exception:  # noqa: BLE001
            text = path.read_text(encoding="utf-8")
    elif path.suffix.lower() == ".md":
        text = path.read_text(encoding="utf-8")
    elif path.suffix.lower() == ".png":
        try:
            from PIL import Image

            with Image.open(path) as img:
                meta: list[str] = []
                for k, v in (img.info or {}).items():
                    meta.append(str(k))
                    meta.append(str(v))
                text = "\n".join(meta)
        except Exception:  # noqa: BLE001
            # invalid/non-PNG file: fall back to printable byte scan
            data = path.read_bytes()[:200_000]
            text = re.sub(rb"[^\x20-\x7e]+", b"\n", data).decode("ascii", errors="ignore")
    else:
        data = path.read_bytes()[:200_000]
        text = re.sub(rb"[^\x20-\x7e]+", b"\n", data).decode("ascii", errors="ignore")
    return _scan_banned(text)


def _ro_connect(path: Path) -> sqlite3.Connection | None:
    if not path.exists():
        return None
    from quantlab.paper.db import read_only_uri

    con = sqlite3.connect(read_only_uri(path), uri=True, timeout=10.0)
    con.row_factory = sqlite3.Row
    return con


def _infer_layer(store: Any, artifacts_dir: Path, paper_db: Path | None, requested: str | None) -> tuple[str, dict[str, Any]]:
    evidence: dict[str, Any] = {}
    synthetic = False
    replay = False
    # synthetic data marker in stock_list
    try:
        if store.has_rows("stock_list"):
            df = store.read_dataset("stock_list")
            if "source" in df.columns and df.height:
                sources = {str(x) for x in df["source"].to_list() if x}
                if any("synthetic_test" in s for s in sources):
                    synthetic = True
                    evidence["synthetic_source"] = True
    except Exception:  # noqa: BLE001
        pass
    if paper_db is not None and paper_db.exists():
        con = _ro_connect(paper_db)
        if con is not None:
            try:
                modes = [r[0] for r in con.execute("SELECT DISTINCT mode FROM daily_runs").fetchall()]
                pmodes = [r[0] for r in con.execute("SELECT DISTINCT mode FROM paper_predictions").fetchall()]
                evidence["run_modes"] = sorted(str(m) for m in modes)
                evidence["prediction_modes"] = sorted(str(m) for m in pmodes)
                if (modes and all(m == "HISTORICAL_REPLAY" for m in modes)) or (pmodes and all(m == "HISTORICAL_REPLAY" for m in pmodes)):
                    replay = True
                if "/replay/" in str(paper_db):
                    replay = True
                    evidence["replay_path"] = True
            except Exception:  # noqa: BLE001
                pass
            finally:
                con.close()
    inferred = "HISTORICAL_REPLAY" if replay else ("SYNTHETIC_TEST" if synthetic else "FORWARD_PAPER")
    if requested:
        if requested not in LAYERS:
            raise ValueError(f"invalid layer {requested!r}; expected one of {LAYERS}")
        if replay and requested == "FORWARD_PAPER":
            raise ValueError("refusing to label a HISTORICAL_REPLAY source as FORWARD_PAPER")
        if synthetic and requested == "FORWARD_PAPER":
            raise ValueError("refusing to label SYNTHETIC_TEST data as FORWARD_PAPER")
        return requested, evidence
    return inferred, evidence


PENDING_LIFECYCLE_STATES = ("PENDING", "WAITING_FOR_ENTRY", "WAITING_FOR_EXIT")
FAILED_LIFECYCLE_STATES = ("FAILED", "BLOCKED", "ERROR")


def _valid_return_value(value: Any) -> float | None:
    """A realized return is valid only when finite and economically plausible."""
    if value is None or isinstance(value, bool):
        return None
    try:
        r = float(value)
    except (TypeError, ValueError):
        return None
    if r != r or r in (float("inf"), float("-inf")):
        return None
    # long-only next-open horizon: loss bounded by -100%; reject absurd magnitudes
    if r < -1.0 or r > 10.0:
        return None
    return r


def count_forward_outcomes(obs: list[dict[str, Any]], evals: list[dict[str, Any]], attempts: list[dict[str, Any]]) -> dict[str, Any]:
    """Split forward outcomes without conflating records, valid returns and failures.

    * ``evaluation_records`` counts every legacy ``evaluations`` row (including
      ``INSUFFICIENT_DATA``) — never presented as valid realized returns.
    * ``valid_realized_returns`` requires a genuine source (TRUE_PROSPECTIVE
      observation), a successful EVALUATED state, a finite plausible return and
      no duplicate/conflicting evaluations for the observation.
    * legacy ``INSUFFICIENT_DATA`` evaluations never count as valid.
    """
    by_obs_evals: dict[str, list[dict[str, Any]]] = {}
    for e in evals:
        by_obs_evals.setdefault(str(e.get("observation_id")), []).append(e)
    by_obs_attempts: dict[str, list[dict[str, Any]]] = {}
    for a in attempts:
        by_obs_attempts.setdefault(str(a.get("observation_id")), []).append(a)

    def _latest_attempt(oid: str) -> dict[str, Any] | None:
        rows = by_obs_attempts.get(oid) or []
        if not rows:
            return None
        rows = sorted(rows, key=lambda r: str(r.get("created_at") or r.get("attempted_at") or ""))
        return rows[-1]

    valid_ids: list[str] = []
    duplicate_conflicts: list[str] = []
    lifecycle_counts: dict[str, int] = {}
    pending = waiting = failed = insufficient = missed = 0
    for o in obs:
        oid = str(o["observation_id"])
        ls = str(o.get("lifecycle_status") or "UNKNOWN")
        lifecycle_counts[ls] = lifecycle_counts.get(ls, 0) + 1
        latest_attempt = _latest_attempt(oid)
        eval_list = by_obs_evals.get(oid) or []
        # effective evaluation state: validated attempts take precedence, legacy row otherwise
        legacy_eval = eval_list[-1] if eval_list else None
        if latest_attempt is not None and latest_attempt.get("lifecycle_state"):
            eff_state = str(latest_attempt["lifecycle_state"])
        elif legacy_eval is not None:
            eff_state = str(legacy_eval.get("status") or "UNKNOWN")
        else:
            eff_state = ls
        if ls in PENDING_LIFECYCLE_STATES or eff_state in PENDING_LIFECYCLE_STATES:
            pending += 1
        if ls == "WAITING_FOR_DATA" or eff_state == "WAITING_FOR_DATA":
            waiting += 1
        if ls in FAILED_LIFECYCLE_STATES or eff_state in FAILED_LIFECYCLE_STATES:
            failed += 1
        if ls == "INSUFFICIENT_DATA" or eff_state == "INSUFFICIENT_DATA":
            insufficient += 1
        if ls == "MISSED" or eff_state == "MISSED":
            missed += 1
        # valid realized return: genuine source + successful evaluation + finite return + no duplicates
        if o.get("provenance") != "TRUE_PROSPECTIVE":
            continue
        candidate_returns: list[float] = []
        if eff_state == "EVALUATED":
            if latest_attempt is not None and latest_attempt.get("lifecycle_state") == "EVALUATED":
                rv = _valid_return_value(latest_attempt.get("realized_return"))
                if rv is not None:
                    candidate_returns.append(rv)
            elif legacy_eval is not None and legacy_eval.get("status") == "EVALUATED":
                rv = _valid_return_value(legacy_eval.get("realized_return"))
                if rv is not None:
                    candidate_returns.append(rv)
        # any conflicting valid legacy rows for the same observation are duplicates
        legacy_valid = [
            rv for e in eval_list if e.get("status") == "EVALUATED"
            for rv in [_valid_return_value(e.get("realized_return"))] if rv is not None
        ]
        if len(legacy_valid) > 1 and len({round(v, 10) for v in legacy_valid}) > 1:
            duplicate_conflicts.append(oid)
            continue
        if candidate_returns:
            valid_ids.append(oid)

    return {
        "evaluation_records": len(evals),
        "valid_realized_returns": len(valid_ids),
        "valid_observation_ids": sorted(valid_ids),
        "duplicate_conflicts": sorted(duplicate_conflicts),
        "pending": pending,
        "waiting_for_data": waiting,
        "failed": failed,
        "insufficient_data": insufficient,
        "missed": missed,
        "lifecycle_counts": dict(sorted(lifecycle_counts.items())),
    }


def _read_forward_summary(forward_db: Path) -> dict[str, Any]:
    con = _ro_connect(forward_db)
    if con is None:
        return {
            "available": False, "n_observations": 0, "by_provenance": {}, "evaluation_records": 0,
            "valid_realized_returns": 0, "pending": 0, "waiting_for_data": 0, "failed": 0,
            "insufficient_data": 0, "missed": 0, "latest_signal_date": None,
            "earliest_target_date": None, "latest_target_date": None, "prediction_latency_s": None,
            "n_true_prospective": 0, "n_backfilled": 0, "n_invalid": 0, "pending_lifecycle": 0,
        }
    try:
        obs = [dict(r) for r in con.execute("SELECT observation_id, strategy_id, signal_date, target_execution_date, provenance, lifecycle_status, computed_at, persistence_confirmed_at FROM observations").fetchall()]
        evals = [dict(r) for r in con.execute("SELECT * FROM evaluations").fetchall()]
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        attempts: list[dict[str, Any]] = []
        if "evaluation_attempts" in tables:
            attempts = [dict(r) for r in con.execute("SELECT * FROM evaluation_attempts").fetchall()]
        proof_counts: dict[str, int] = {}
        try:
            confs = [dict(r) for r in con.execute("SELECT observation_id, confirmed, proof_level, provenance FROM publication_confirmations").fetchall()]
            conf_map = {c["observation_id"]: c for c in confs}
        except sqlite3.OperationalError:
            conf_map = {}
    finally:
        con.close()
    by_prov: dict[str, int] = {}
    by_strategy: dict[str, int] = {}
    invalid_ids: set[str] = set()
    for o in obs:
        by_prov[o["provenance"]] = by_prov.get(o["provenance"], 0) + 1
        by_strategy[o["strategy_id"]] = by_strategy.get(o["strategy_id"], 0) + 1
        if o.get("provenance") == "INVALID" or o.get("lifecycle_status") == "INVALID":
            invalid_ids.add(str(o["observation_id"]))
        schema_proof = "LEGACY_V1"
        c = conf_map.get(o["observation_id"])
        if c is not None and c.get("confirmed") and c.get("proof_level") == "V3_PERSISTENCE_CONFIRMED":
            schema_proof = "PERSISTENCE_CONFIRMED_V3"
        elif o.get("computed_at"):
            schema_proof = "LEGACY_V2"
        proof_counts[schema_proof] = proof_counts.get(schema_proof, 0) + 1
    latencies = []
    for o in obs:
        if o.get("persistence_confirmed_at") and o.get("computed_at"):
            try:
                a = dt.datetime.fromisoformat(str(o["computed_at"]).replace("Z", "+00:00"))
                b = dt.datetime.fromisoformat(str(o["persistence_confirmed_at"]).replace("Z", "+00:00"))
                latencies.append((b - a).total_seconds())
            except Exception:  # noqa: BLE001
                pass
    outcomes = count_forward_outcomes(obs, evals, attempts)
    signals = sorted(str(o["signal_date"])[:10] for o in obs if o.get("signal_date"))
    targets = sorted(str(o["target_execution_date"])[:10] for o in obs if o.get("target_execution_date"))
    legacy_insufficient = sum(1 for e in evals if str(e.get("status")) == "INSUFFICIENT_DATA")
    return {
        "available": True,
        "n_observations": len(obs),
        "by_provenance": dict(sorted(by_prov.items())),
        "by_strategy": dict(sorted(by_strategy.items())),
        "proof_grade_counts": dict(sorted(proof_counts.items())),
        "n_true_prospective": by_prov.get("TRUE_PROSPECTIVE", 0),
        "n_backfilled": by_prov.get("BACKFILLED", 0),
        "n_invalid": len(invalid_ids),
        "evaluation_records": outcomes["evaluation_records"],
        "valid_realized_returns": outcomes["valid_realized_returns"],
        "duplicate_conflicts": outcomes["duplicate_conflicts"],
        "pending": outcomes["pending"],
        "waiting_for_data": outcomes["waiting_for_data"],
        "failed": outcomes["failed"],
        "insufficient_data": outcomes["insufficient_data"],
        "missed": outcomes["missed"],
        "lifecycle_counts": outcomes["lifecycle_counts"],
        "legacy_insufficient_data_evaluations": legacy_insufficient,
        # backward-compatible aliases kept explicit about their meaning
        "n_evaluations": outcomes["evaluation_records"],
        "pending_lifecycle": outcomes["pending"] + outcomes["waiting_for_data"],
        "latest_signal_date": signals[-1] if signals else None,
        "earliest_target_date": targets[0] if targets else None,
        "latest_target_date": targets[-1] if targets else None,
        "prediction_latency_s": (sum(latencies) / len(latencies)) if latencies else None,
    }


def _read_account_summary(paper_db: Path, layer: str, authority: dict[str, Any] | None = None) -> dict[str, Any]:
    con = _ro_connect(paper_db)
    if con is None:
        return {"available": False, "layer": layer, "accounts": [], "aggregate": {}, "n_paper_accounts": 0, "n_benchmark_accounts": 0, "status_counts": {}}
    try:
        acc_rows = [dict(r) for r in con.execute("SELECT account_id, strategy_id, account_type, status, initial_capital, total_equity, nav, available_cash, frozen_cash, unsettled_cash, market_value, realized_pnl, unrealized_pnl, daily_pnl, total_cost, cumulative_pnl FROM accounts ORDER BY account_id").fetchall()]
        latest_nav_rows = [dict(r) for r in con.execute("SELECT a.account_id, n.nav, n.daily_return, n.drawdown, n.trading_date FROM accounts a LEFT JOIN nav_history n ON n.account_id=a.account_id AND n.trading_date=(SELECT MAX(trading_date) FROM nav_history WHERE account_id=a.account_id)").fetchall()]
        nav_map = {r["account_id"]: r for r in latest_nav_rows}
        pos_counts = {r[0]: r[1] for r in con.execute("SELECT account_id, COUNT(*) FROM positions WHERE total_quantity>0 GROUP BY account_id").fetchall()}
        cost_map = {r[0]: r[1] for r in con.execute("SELECT account_id, SUM(CAST(total_cost AS REAL)) FROM trades GROUP BY account_id").fetchall()}
        alerts = con.execute("SELECT COUNT(*) FROM risk_alerts").fetchone()[0]
        latest_td = con.execute("SELECT MAX(trading_date) FROM nav_history").fetchone()[0]
        try:
            runs = con.execute("SELECT run_id, status FROM daily_runs WHERE mode='FORWARD_PAPER' ORDER BY run_date DESC LIMIT 1").fetchall()
            latest_run = {"status": runs[0]["status"]} if runs else None
        except Exception:  # noqa: BLE001
            latest_run = None
    finally:
        con.close()
    accounts = []
    paper_navs = []
    for a in acc_rows:
        navrow = nav_map.get(a["account_id"], {})
        nav = float(navrow.get("nav") or a["nav"] or 0)
        equity = float(a["total_equity"] or 0)
        init = float(a["initial_capital"] or 1_000_000)
        total_cash = float(a["available_cash"] or 0) + float(a["frozen_cash"] or 0) + float(a["unsettled_cash"] or 0)
        item = {
            "account_id": a["account_id"],
            "strategy": a["strategy_id"],
            "account_type": a["account_type"],
            "status": a["status"],
            "nav": round(nav, 6),
            "cumulative_return": round(nav - 1.0, 6),
            "daily_return": (round(float(navrow["daily_return"]), 6) if navrow.get("daily_return") is not None else None),
            "max_drawdown": (round(float(navrow["drawdown"]), 6) if navrow.get("drawdown") is not None else None),
            "total_equity": round(equity, 2),
            "cash_ratio": round(total_cash / equity, 6) if equity > 0 else None,
            "n_positions": int(pos_counts.get(a["account_id"], 0)),
            "cost_ratio": round(float(cost_map.get(a["account_id"], 0.0)) / init, 6) if init > 0 else None,
            "reconciliation_anomaly": a["status"] == "RECONCILIATION_BLOCKED",
        }
        accounts.append(item)
        if a["account_type"] == "PAPER":
            paper_navs.append(nav)
    status_counts: dict[str, int] = {}
    for a in acc_rows:
        status_counts[a["status"]] = status_counts.get(a["status"], 0) + 1
    # --- Derived Benchmark v2 authority overlay (restated fields; original ledger immutable)
    benchmark_authority_used = False
    bm_by_acc = {}
    if authority and authority.get("available"):
        benchmark_authority_used = True
        bm_by_acc = authority.get("accounts") or {}
        for item in accounts:
            aid = item["account_id"]
            b = bm_by_acc.get(aid)
            if not b:
                continue
            item["original_stored_nav"] = b.get("original_stored_nav")
            item["derived_nav"] = b.get("derived_nav")
            item["original_daily_return"] = b.get("original_daily_return")
            item["derived_daily_return"] = b.get("derived_daily_return")
            item["cumulative_return"] = b.get("cumulative_return") if b.get("cumulative_return") is not None else item.get("cumulative_return")
            item["benchmark_status"] = b.get("benchmark_status")
            item["benchmark_source"] = b.get("benchmark_source")
            item["restatement_reason"] = b.get("restatement_reason")
            item["calculation_version"] = b.get("calculation_version")
            item["matched_interval"] = b.get("matched_interval")
            item["is_placeholder_original"] = bool(b.get("is_placeholder_original") or b.get("stored_is_placeholder"))
            if b.get("account_type") == "PAPER":
                item["benchmark_matched_return"] = b.get("benchmark_matched_return")
                item["arithmetic_excess_return"] = b.get("arithmetic_excess_return")
                item["geometric_relative_return"] = b.get("geometric_relative_return")
                if b.get("cumulative_return") is not None:
                    item["cumulative_return"] = b.get("cumulative_return")
    agg = {
        "paper_mean_nav": round(sum(paper_navs) / len(paper_navs), 6) if paper_navs else None,
        "paper_min_nav": round(min(paper_navs), 6) if paper_navs else None,
        "paper_max_nav": round(max(paper_navs), 6) if paper_navs else None,
        "paper_mean_cumulative_return": round(sum(paper_navs) / len(paper_navs) - 1.0, 6) if paper_navs else None,
        "risk_alerts_total": int(alerts),
        "latest_run": latest_run,
    }
    if benchmark_authority_used:
        ba = authority.get("aggregate") or {}
        agg.update({
            "initial_capital_cny": ba.get("initial_capital_cny"),
            "total_equity_cny": ba.get("total_equity_cny"),
            "derived_daily_return": ba.get("derived_daily_return"),
            "derived_cumulative_return": ba.get("derived_cumulative_return"),
            "cumulative_return": ba.get("cumulative_return"),
            "benchmark_status": ba.get("benchmark_status"),
            "benchmark_source": ba.get("benchmark_source"),
            "csi500_matched_return": ba.get("csi500_matched_return"),
            "csi500_cumulative_return": ba.get("csi500_cumulative_return"),
            "csi500_derived_nav": ba.get("csi500_derived_nav"),
            "csi500_original_stored_nav": ba.get("csi500_original_stored_nav"),
            "equal_weight_matched_return": ba.get("equal_weight_matched_return"),
            "equal_weight_cumulative_return": ba.get("equal_weight_cumulative_return"),
            "equal_weight_derived_nav": ba.get("equal_weight_derived_nav"),
            "arithmetic_excess_return": ba.get("arithmetic_excess_return"),
            "geometric_relative_return": ba.get("geometric_relative_return"),
            "matched_interval": ba.get("matched_interval"),
            "calculation_version": ba.get("calculation_version"),
        })
    return {
        "available": True,
        "layer": layer,
        "as_of_trading_date": latest_td,
        "accounts": accounts,
        "n_accounts": len(accounts),
        "n_paper_accounts": sum(1 for a in acc_rows if a["account_type"] == "PAPER"),
        "n_benchmark_accounts": sum(1 for a in acc_rows if a["account_type"] != "PAPER"),
        "status_counts": dict(sorted(status_counts.items())),
        "aggregate": agg,
        "derived_benchmark_v2": {
            "used": benchmark_authority_used,
            "view_label": (authority or {}).get("view_label") if benchmark_authority_used else None,
            "calculation_version": (authority or {}).get("calculation_version") if benchmark_authority_used else None,
            "trading_date": (authority or {}).get("trading_date") if benchmark_authority_used else None,
            "original_paper_db_modified": False,
            "placeholders": [
                {"account_id": p.get("account_id"), "trading_date": p.get("trading_date"), "original_stored_nav": p.get("original_stored_nav"), "derived_nav": p.get("derived_nav"), "placeholder_dates": p.get("placeholder_dates") or []}
                for p in ((authority or {}).get("placeholders") or [])
            ] if benchmark_authority_used else [],
        } if benchmark_authority_used else {"used": False},
        "note": "normalized NAV/returns/ratios only; no individual holdings, symbols, quantities or target weights; derived benchmark v2 fields are restated from local standardized data while the original ledger stays immutable",
    }


def _sanitize_health(health: dict[str, Any]) -> dict[str, Any]:
    def strip(obj: Any) -> Any:
        if isinstance(obj, dict):
            out = {}
            for k, v in obj.items():
                if k in ("path", "payload_path", "confirmation_path", "lock", "deployment_root", "repo_root_current", "raw_path"):
                    continue
                if k == "latest_backup" and isinstance(v, dict):
                    out[k] = {kk: vv for kk, vv in v.items() if kk in ("name", "mtime")}
                    continue
                out[k] = strip(v)
            return out
        if isinstance(obj, list):
            return [strip(x) for x in obj]
        if isinstance(obj, str):
            return _redact_text(obj)
        return obj

    return {
        "schema": "quantlab.runtime_health_summary.v1",
        "generated_at": health.get("generated_at"),
        "overall_state": health.get("overall_state"),
        "states": {k: v.get("state") for k, v in health.get("sections", {}).items()},
        "metrics": strip(health.get("metrics", {})),
        "run_state": strip(health.get("run_state", {})),
        "code_version": health.get("code_version"),
        "runtime_identity": strip(health.get("runtime_identity_public") or {}),
        "recent_errors": health.get("recent_errors"),
    }


def _render_dashboard_preview_png(summary: dict[str, Any], out_path: Path) -> None:
    from PIL import Image, ImageDraw, ImageFont

    W, H = 1200, 680
    img = Image.new("RGB", (W, H), "#f4f6fb")
    draw = ImageDraw.Draw(img)
    try:
        title_font = ImageFont.load_default(size=22)
        head_font = ImageFont.load_default(size=15)
        body_font = ImageFont.load_default(size=13)
    except TypeError:
        title_font = head_font = body_font = ImageFont.load_default()
    layer = summary["layer"]
    banner_color = "#b45309" if layer == "HISTORICAL_REPLAY" else ("#6d28d9" if layer == "SYNTHETIC_TEST" else "#0e7490")
    draw.rectangle([0, 0, W, 64], fill="#0b2a4a")
    draw.text((24, 14), "QuantLab Runtime Preview (sanitized)", fill="#ffffff", font=title_font)
    draw.rectangle([0, 64, W, 92], fill=banner_color)
    draw.text((24, 70), f"LAYER: {layer} · No holdings · No prediction tickers · No raw bars · No secrets", fill="#ffffff", font=body_font)
    draw.text((24, 104), f"Generated: {summary['generated_at']}   Data version: {summary['data_version']}", fill="#334155", font=body_font)
    # KPI tiles (2 rows x 4)
    items = summary["items"]
    tiles = [
        ("Health", items["health_overall"]["value"]),
        ("Data readiness", items["data_readiness"]["value"]),
        ("Latest trading day", items["latest_trading_day"]["value"]),
        ("Daily run", items["daily_run_status"]["value"]),
        ("Paper accounts", items["paper_account_count"]["value"]),
        ("Paper mean NAV", items["paper_aggregate_nav"]["value"].get("mean_nav") if isinstance(items["paper_aggregate_nav"]["value"], dict) else None),
        ("Forward TRUE_PROSPECTIVE", items["forward_true_prospective"]["value"]),
        ("Forward BACKFILLED", items["forward_backfilled"]["value"]),
    ]
    tw, th, gap = 272, 86, 16
    x0, y0 = 24, 140
    for i, (k, v) in enumerate(tiles):
        r, c = divmod(i, 4)
        x = x0 + c * (tw + gap)
        y = y0 + r * (th + gap)
        draw.rounded_rectangle([x, y, x + tw, y + th], radius=10, fill="#ffffff", outline="#dbe3ef", width=1)
        draw.text((x + 12, y + 10), k.upper(), fill="#64748b", font=body_font)
        draw.text((x + 12, y + 34), str(v), fill="#0f172a", font=head_font)
    # Account NAV bars (normalized, account ids only; no holdings)
    y = 360
    draw.rounded_rectangle([24, y, W - 24, H - 56], radius=10, fill="#ffffff", outline="#dbe3ef", width=1)
    draw.text((40, y + 14), "Normalized NAV by account (paper accounts; no holdings shown)", fill="#0b2a4a", font=head_font)
    accts = summary.get("_accounts_for_preview") or []
    if accts:
        navs = [a["nav"] for a in accts if a.get("account_type") == "PAPER"] or [a["nav"] for a in accts]
        labels = [a["account_id"] for a in accts if a.get("account_type") == "PAPER"] or [a["account_id"] for a in accts]
        if navs:
            lo, hi = min(navs + [0.8]), max(navs + [1.2])
            span = max(hi - lo, 0.2)
            base_y = H - 90
            bar_h_max = 190
            n = len(navs)
            bar_w = max(12, min(60, int((W - 120) / max(n, 1) / 1.6)))
            spacing = (W - 120) / max(n, 1)
            for i, (lab, nav) in enumerate(zip(labels, navs, strict=False)):
                h = int(max(4, (nav - lo) / span * bar_h_max))
                bx = int(60 + i * spacing)
                color = "#16a34a" if nav >= 1.0 else "#dc2626"
                draw.rectangle([bx, base_y - h, bx + bar_w, base_y], fill=color)
                draw.text((bx, base_y + 6), f"{lab}", fill="#334155", font=body_font)
                draw.text((bx, base_y - h - 16), f"{nav:.3f}", fill="#0f172a", font=body_font)
    else:
        draw.text((40, y + 60), "No paper accounts in source; empty state shown.", fill="#64748b", font=body_font)
    footer = "Sanitized preview generated from aggregate fields only — replay is never shown as forward performance."
    draw.text((24, H - 34), footer, fill="#64748b", font=body_font)
    img.save(out_path, format="PNG", optimize=True)



def _manifests_export(store: Any) -> dict[str, Any]:
    try:
        from quantlab.operations.run_manifest import manifests_headline

        return manifests_headline(store, limit=8)
    except Exception as exc:  # noqa: BLE001
        return {"schema": "quantlab.run_manifest_headline.v1", "recorded_count": 0, "inferred_count": 0, "items": [], "error": type(exc).__name__}


def export_runtime(
    store: Any,
    *,
    out_dir: Path | str = "docs/runtime",
    layer: str | None = None,
    paper_db: Path | str | None = None,
    forward_db: Path | str | None = None,
    now: dt.datetime | None = None,
) -> dict[str, Any]:
    """Write sanitized runtime artifacts (read-only on sources)."""
    from quantlab.paper.db import PaperStore

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    arts = Path(store.settings.artifacts_dir)
    pdb_path = Path(paper_db) if paper_db else (arts / "paper" / "paper.sqlite")
    fdb_path = Path(forward_db) if forward_db else (arts / "forward" / "forward.sqlite")
    temp_dir = None
    if pdb_path.exists():
        ps_ro = PaperStore(pdb_path, read_only=True)
    else:
        temp_dir = Path(tempfile.mkdtemp(prefix="quantlab_runtime_ro_"))
        ps_ro = PaperStore(temp_dir / "paper.sqlite")
    resolved_layer, layer_evidence = _infer_layer(store, arts, pdb_path if pdb_path.exists() else None, layer)
    now_cst = (now or dt.datetime.now(dt.UTC)).astimezone(CST)
    try:
        health = collect_health(store, "all", paper_store=ps_ro, now=now_cst)
    finally:
        if temp_dir is not None:
            shutil.rmtree(temp_dir, ignore_errors=True)
    health_summary = _sanitize_health(health)
    forward_summary = _read_forward_summary(fdb_path)
    forward_summary.update({"schema": "quantlab.runtime_forward_summary.v1", "layer": resolved_layer, "generated_at": iso_ts(), "note": "historical replay / paper labels are never presented as true forward evidence"})
    # two independent forward tracks (never merged) + runtime identity + derived benchmark authority
    try:
        from types import SimpleNamespace

        from quantlab.operations.forward_summary import forward_summary as build_two_track
        from quantlab.operations.runtime_identity import (
            compute_runtime_identity,
            sanitize_runtime_identity,
        )

        two_track_raw = build_two_track(SimpleNamespace(settings=store.settings))
        runtime_ident = sanitize_runtime_identity(compute_runtime_identity(store))
    except Exception as exc:  # noqa: BLE001
        two_track_raw = {"schema": "quantlab.forward_summary.v2", "available": False, "error": type(exc).__name__, "tracks": {}}
        runtime_ident = {"consistency_state": "UNKNOWN", "warnings": [f"runtime identity unavailable: {type(exc).__name__}"]}
    def _export_track(t: dict[str, Any], label: str) -> dict[str, Any]:
        keep = (
            "track", "available", "provenance", "proof_grade", "proof_grade_counts", "model", "cadence",
            "frozen_count", "evaluated_count", "partially_evaluated_count", "pending_count", "missed_count",
            "failed_count", "insufficient_data_count", "valid_realized_return_count", "evaluation_records",
            "legacy_insufficient_data_evaluation_records", "duplicate_conflicts", "true_prospective_count",
            "backfilled_count", "invalid_count", "signal_date", "target_execution_date", "data_cutoff",
            "latest_signal_date", "latest_evaluation_date", "data_version", "by_provenance", "proof_grade_counts",
            "missed_schedule", "per_day",
        )
        out_t = {k: t.get(k) for k in keep if k in t}
        out_t["track"] = t.get("track")
        out_t["source_label"] = label
        pd = []
        for d in out_t.get("per_day") or []:
            row = {k: v for k, v in d.items() if k in ("signal_date", "target_execution_date", "data_cutoff", "data_version", "frozen", "evaluated", "partially_evaluated", "pending", "missed", "valid_realized_returns", "true_prospective", "backfilled", "provenance", "proof_grade", "n_symbols")}
            pd.append(row)
        out_t["per_day"] = pd
        return out_t
    tracks_raw = two_track_raw.get("tracks") or {}
    export_tracks = {
        "schema": two_track_raw.get("schema", "quantlab.forward_summary.v2"),
        "available": bool(two_track_raw.get("available", True)) if two_track_raw.get("tracks") else False,
        "tracks": {
            "CONTINUOUS_PAPER_ACCOUNT_FORWARD": _export_track(tracks_raw.get("CONTINUOUS_PAPER_ACCOUNT_FORWARD") or {}, "legacy forward observation ledger"),
            "DAILY_FACTOR_OBSERVATION_V3": _export_track(tracks_raw.get("DAILY_FACTOR_OBSERVATION_V3") or {}, "daily factor observation V3 ledger"),
        },
        "separation": {"independent_models": True, "merged_counts": False, "rule": "two independent forward tracks are never merged or summed; backfilled legacy records are not true prospective; daily observations are not paper orders"},
        "headline": two_track_raw.get("headline") or {},
    }
    try:
        from quantlab.operations.benchmark_authority import build_benchmark_authority

        authority = build_benchmark_authority(store, paper_db=pdb_path, paper_store=ps_ro) if pdb_path.exists() else None
    except Exception as exc:  # noqa: BLE001
        authority = {"available": False, "reason": type(exc).__name__}
    account_summary = _read_account_summary(pdb_path, resolved_layer, authority=authority)
    account_summary.update({"schema": "quantlab.runtime_account_summary.v1", "generated_at": iso_ts()})
    latest_run = health.get("run_state", {}) or {}
    metrics = health.get("metrics", {})
    data_sec = health.get("sections", {}).get("data", {})
    sched_sec = health.get("sections", {}).get("scheduler", {})
    backup = metrics.get("latest_backup") or {}
    agg = account_summary.get("aggregate", {})
    try:
        data_version = store.compute_data_version(record=False)
    except Exception:  # noqa: BLE001
        data_version = None
    items: dict[str, Any] = {
        "schema_version": {"value": "quantlab.runtime_export.v1"},
        "layer": {"value": resolved_layer},
        "data_version": {"value": data_version},
        "latest_trading_day": {"value": metrics.get("latest_trading_day")},
        "latest_stock_date": {"value": metrics.get("latest_stock_date")},
        "latest_index_date": {"value": metrics.get("latest_index_date")},
        "data_readiness": {"value": data_sec.get("readiness_status")},
        "daily_run_status": {"value": latest_run.get("status"), "trading_date": latest_run.get("trading_date")},
        "daily_run_last_success": {"value": latest_run.get("last_success")},
        "paper_account_count": {"value": account_summary.get("n_paper_accounts")},
        "paper_benchmark_account_count": {"value": account_summary.get("n_benchmark_accounts")},
        "paper_aggregate_nav": {"value": {"mean_nav": agg.get("paper_mean_nav"), "min_nav": agg.get("paper_min_nav"), "max_nav": agg.get("paper_max_nav"), "mean_cumulative_return": agg.get("paper_mean_cumulative_return")}},
        "paper_account_status_counts": {"value": account_summary.get("status_counts", {})},
        "forward_predictions_total": {"value": forward_summary.get("n_observations")},
        "forward_true_prospective": {"value": forward_summary.get("n_true_prospective")},
        "forward_backfilled": {"value": forward_summary.get("n_backfilled")},
        "forward_invalid": {"value": forward_summary.get("n_invalid")},
        "forward_evaluation_records": {"value": forward_summary.get("evaluation_records")},
        "forward_valid_realized_returns": {"value": forward_summary.get("valid_realized_returns")},
        "forward_pending": {"value": forward_summary.get("pending")},
        "forward_waiting_for_data": {"value": forward_summary.get("waiting_for_data")},
        "forward_failed": {"value": forward_summary.get("failed")},
        "scheduler_gate": {"value": (sched_sec.get("gate") or {}).get("action"), "state": sched_sec.get("state")},
        "backup_latest": {"value": {"name": backup.get("name"), "mtime": backup.get("mtime")}},
        "health_overall": {"value": health.get("overall_state")},
        "reconciliation_anomalies": {"value": metrics.get("reconciliation_anomalies")},
    }
    v2_items: dict[str, Any] = {
        "runtime_loaded_code_version": {"value": runtime_ident.get("code_version")},
        "runtime_process_start_commit": {"value": runtime_ident.get("process_start_commit")},
        "runtime_source_head_commit": {"value": runtime_ident.get("source_head_commit")},
        "runtime_frontend_build_commit": {"value": runtime_ident.get("frontend_build_commit")},
        "runtime_consistency_state": {"value": runtime_ident.get("consistency_state")},
        "runtime_build_id": {"value": runtime_ident.get("build_id")},
        "forward_daily_v3_frozen": {"value": ((export_tracks.get("tracks") or {}).get("DAILY_FACTOR_OBSERVATION_V3") or {}).get("frozen_count")},
        "forward_daily_v3_evaluated": {"value": ((export_tracks.get("tracks") or {}).get("DAILY_FACTOR_OBSERVATION_V3") or {}).get("evaluated_count")},
        "forward_daily_v3_pending": {"value": ((export_tracks.get("tracks") or {}).get("DAILY_FACTOR_OBSERVATION_V3") or {}).get("pending_count")},
        "forward_legacy_frozen": {"value": ((export_tracks.get("tracks") or {}).get("CONTINUOUS_PAPER_ACCOUNT_FORWARD") or {}).get("frozen_count")},
        "forward_legacy_true_prospective": {"value": ((export_tracks.get("tracks") or {}).get("CONTINUOUS_PAPER_ACCOUNT_FORWARD") or {}).get("true_prospective_count")},
        "forward_legacy_backfilled": {"value": ((export_tracks.get("tracks") or {}).get("CONTINUOUS_PAPER_ACCOUNT_FORWARD") or {}).get("backfilled_count")},
        "benchmark_calculation_version": {"value": (authority or {}).get("calculation_version") if isinstance(authority, dict) else None},
        "benchmark_placeholders_present": {"value": bool((authority or {}).get("placeholders")) if isinstance(authority, dict) else None},
        "benchmark_csi500_derived_nav": {"value": (((authority or {}).get("benchmarks") or {}).get("B002") or {}).get("derived_nav") if isinstance(authority, dict) else None},
        "benchmark_equal_weight_derived_nav": {"value": (((authority or {}).get("benchmarks") or {}).get("B001") or {}).get("derived_nav") if isinstance(authority, dict) else None},
        "paper_derived_cumulative_return": {"value": (agg or {}).get("derived_cumulative_return")},
    }
    trading_day = metrics.get("latest_trading_day") or data_sec.get("expected_trading_date") or now_cst.date().isoformat()
    summary = {
        "schema": "quantlab.runtime_export.v1",
        "generated_at": iso_ts(),
        "layer": resolved_layer,
        "layer_evidence": layer_evidence,
        "layer_note": {
            "FORWARD_PAPER": "real local paper-trading simulation state (not a broker, no real money)",
            "HISTORICAL_REPLAY": "historical replay / DEMO only — never true prospective forward evidence",
            "SYNTHETIC_TEST": "synthetic TEST DATA only — never real market evidence",
        }[resolved_layer],
        "data_version": data_version,
        "trading_day": trading_day,
        "n_summary_items": len(REQUIRED_ITEMS),
        "items": items,
        "account_aggregate": agg,
        "forward_headline": {k: forward_summary.get(k) for k in ("available", "n_observations", "by_provenance", "proof_grade_counts", "n_true_prospective", "n_backfilled", "n_invalid", "evaluation_records", "valid_realized_returns", "pending", "waiting_for_data", "failed", "insufficient_data", "missed", "legacy_insufficient_data_evaluations", "latest_signal_date", "prediction_latency_s")},
        "health_headline": {"overall_state": health.get("overall_state"), "states": health_summary["states"], "code_version": health.get("code_version")},
        "scheduler_headline": {"state": sched_sec.get("state"), "gate_action": (sched_sec.get("gate") or {}).get("action")},
        "runtime_identity": runtime_ident,
        "runtime_consistency_state": runtime_ident.get("consistency_state"),
        "forward_tracks": export_tracks,
        "derived_benchmark": {
            "view_label": (authority or {}).get("view_label") if isinstance(authority, dict) else None,
            "calculation_version": (authority or {}).get("calculation_version") if isinstance(authority, dict) else None,
            "available": bool((authority or {}).get("available")) if isinstance(authority, dict) else False,
            "trading_date": (authority or {}).get("trading_date") if isinstance(authority, dict) else None,
            "placeholders_count": (((authority or {}).get("placeholder_rows_count")) if isinstance(authority, dict) and (authority or {}).get("placeholder_rows_count") is not None else (len((authority or {}).get("placeholders") or []) if isinstance(authority, dict) else 0)),
            "original_paper_db_modified": False,
            "aggregate": ((authority or {}).get("aggregate") or {}) if isinstance(authority, dict) else None,
        },
        "run_manifests": _manifests_export(store),
        "note": "field-allowlist export; no holdings, prediction tickers, target weights, raw bars, secrets, env vars, absolute paths or local database files",
    }
    # versioned v2 runtime summary (new contract; v1 latest.json keeps its 26 items unchanged)
    summary_v2 = {
        "schema": "quantlab.runtime_export.v2",
        "generated_at": summary["generated_at"],
        "layer": resolved_layer,
        "data_version": data_version,
        "trading_day": trading_day,
        "runtime_identity": runtime_ident,
        "runtime_consistency_state": runtime_ident.get("consistency_state"),
        "forward_tracks": export_tracks,
        "derived_benchmark": summary["derived_benchmark"],
        "run_manifests": summary["run_manifests"],
        "items": v2_items,
        "note": "versioned runtime summary v2: runtime identity/consistency + two-track forward summary + derived benchmark fields + run manifests; sanitized allowlist only",
    }
    # markdown
    md_lines = [
        f"# QuantLab Runtime Summary — {resolved_layer}",
        "",
        f"- Generated: {summary['generated_at']}",
        f"- Layer: **{resolved_layer}** — {summary['layer_note']}",
        f"- Data version: {data_version}",
        f"- Trading day: {trading_day}",
        f"- Health: {health.get('overall_state')}",
        "",
        f"## {len(REQUIRED_ITEMS)} summary items",
        "",
        "| # | item | value |",
        "|---|---|---|",
    ]
    for i, key in enumerate(REQUIRED_ITEMS, start=1):
        val = items[key].get("value")
        if isinstance(val, (dict, list)):
            val_s = json.dumps(val, ensure_ascii=False, sort_keys=True)
        else:
            val_s = str(val)
        md_lines.append(f"| {i} | {key} | {val_s} |")
    md_lines += ["", "No individual holdings, prediction tickers, target weights, raw bars, secrets or local paths are included. Historical replay is never presented as forward evidence.", ""]
    md = "\n".join(md_lines)
    # sanitize every artifact before writing
    md = _redact_text(md)
    summary = json.loads(_redact_text(json.dumps(summary, ensure_ascii=False, sort_keys=True, default=str)))
    forward_summary = json.loads(_redact_text(json.dumps(forward_summary, ensure_ascii=False, sort_keys=True, default=str)))
    account_summary = json.loads(_redact_text(json.dumps(account_summary, ensure_ascii=False, sort_keys=True, default=str)))
    health_summary = json.loads(_redact_text(json.dumps(health_summary, ensure_ascii=False, sort_keys=True, default=str)))
    summary_v2 = json.loads(_redact_text(json.dumps(summary_v2, ensure_ascii=False, sort_keys=True, default=str)))
    # files
    latest_json = out / "latest.json"
    latest_md = out / "latest.md"
    atomic_write_text(latest_json, json.dumps(summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    atomic_write_text(latest_md, md)
    daily_dir = out / "daily"
    daily_dir.mkdir(parents=True, exist_ok=True)
    daily_json = daily_dir / f"{trading_day}.json"
    daily_md = daily_dir / f"{trading_day}.md"
    atomic_write_text(daily_json, json.dumps({**summary, "daily_date": trading_day}, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    daily_lines = [f"# QuantLab Runtime Daily — {trading_day} ({resolved_layer})", "", f"- Generated: {summary['generated_at']}", f"- Health: {health.get('overall_state')} | Data readiness: {items['data_readiness']['value']} | Daily run: {items['daily_run_status']['value']}", f"- Paper accounts: {items['paper_account_count']['value']} | mean NAV: {(agg or {}).get('paper_mean_nav')}", f"- Forward: predictions={forward_summary.get('n_observations')} true_prospective={forward_summary.get('n_true_prospective')} backfilled={forward_summary.get('n_backfilled')} evaluation_records={forward_summary.get('evaluation_records')} valid_realized_returns={forward_summary.get('valid_realized_returns')} pending={forward_summary.get('pending')} waiting_for_data={forward_summary.get('waiting_for_data')} failed={forward_summary.get('failed')}", f"- Scheduler: {(sched_sec.get('gate') or {}).get('action')} | Backup: {backup.get('name')}", "", f"Layer note: {summary['layer_note']}", ""]
    atomic_write_text(daily_md, _redact_text("\n".join(daily_lines)))
    atomic_write_text(out / "forward_summary.json", json.dumps(forward_summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    atomic_write_text(out / "account_summary.json", json.dumps(account_summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    atomic_write_text(out / "health_summary.json", json.dumps(health_summary, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    atomic_write_text(out / "summary_v2.json", json.dumps(summary_v2, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
    preview_data = dict(summary)
    preview_data["_accounts_for_preview"] = account_summary.get("accounts", [])
    _render_dashboard_preview_png(preview_data, out / "dashboard_preview.png")
    files = [latest_json, latest_md, daily_json, daily_md, out / "forward_summary.json", out / "account_summary.json", out / "health_summary.json", out / "summary_v2.json", out / "dashboard_preview.png"]
    return {
        "schema": "quantlab.runtime_export_result.v1",
        "out_dir": str(out),
        "layer": resolved_layer,
        "files": [{"name": str(p.relative_to(out)), "bytes": p.stat().st_size} for p in files if p.exists()],
        "n_items": len(REQUIRED_ITEMS),
        "total_bytes": sum(p.stat().st_size for p in files if p.exists()),
        "trading_day": trading_day,
    }


def verify_runtime_export(out_dir: Path | str = "docs/runtime") -> dict[str, Any]:
    """Scan ALL exported artifacts (including screenshots/extra files) for banned content and validate structure/size."""
    out = Path(out_dir)
    issues: list[str] = []
    hits: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    required_files = ["latest.json", "latest.md", "forward_summary.json", "account_summary.json", "health_summary.json", "summary_v2.json", "dashboard_preview.png"]
    allowed_top = {"schema", "generated_at", "layer", "layer_evidence", "layer_note", "data_version", "trading_day", "n_summary_items", "items", "account_aggregate", "forward_headline", "health_headline", "scheduler_headline", "note", "daily_date", "runtime_identity", "runtime_consistency_state", "forward_tracks", "derived_benchmark", "run_manifests"}
    allowed_v2_top = {"schema", "generated_at", "layer", "data_version", "trading_day", "runtime_identity", "runtime_consistency_state", "forward_tracks", "derived_benchmark", "run_manifests", "items", "note"}
    allowed_names = set(required_files)
    for name in required_files:
        p = out / name
        if not p.exists():
            issues.append(f"missing required file {name}")
            continue
    if (out / "daily").exists():
        daily_files = sorted(x for x in (out / "daily").rglob("*") if x.is_file())
        if not daily_files:
            issues.append("missing daily/ exports")
        for p in daily_files:
            rel = str(p.relative_to(out))
            if not (p.name.endswith(".json") or p.name.endswith(".md")):
                issues.append(f"unexpected non-json/md file in daily/: {rel}")
            allowed_names.add(rel)
    else:
        issues.append("missing daily/ exports")
    # screenshots/ is allowed (png only) and scanned like every other file
    if (out / "screenshots").exists():
        for p in (out / "screenshots").rglob("*"):
            if p.is_file():
                rel = str(p.relative_to(out))
                if p.suffix.lower() != ".png":
                    issues.append(f"unexpected non-png file in screenshots/: {rel}")
                allowed_names.add(rel)
    # collect all files recursively (including extra/unknown files)
    all_files = sorted(p for p in out.rglob("*") if p.is_file())
    for p in all_files:
        rel = str(p.relative_to(out))
        sz = p.stat().st_size
        files.append({"name": rel, "bytes": sz})
        if rel not in allowed_names:
            issues.append(f"unexpected extra file outside allowlist: {rel}")
        if sz > MAX_FILE_BYTES:
            issues.append(f"{rel} exceeds size limit ({sz} > {MAX_FILE_BYTES})")
        hits.extend([{**h, "file": rel} for h in _scan_banned_file(p)])
    total = sum(f["bytes"] for f in files)
    if total > MAX_TOTAL_BYTES:
        issues.append(f"total export size exceeds limit ({total} > {MAX_TOTAL_BYTES})")
    if hits:
        issues.append(f"banned content detected in {len(hits)} places")
    # structure / allowlist checks for latest and every daily json
    latest_layer = None
    if (out / "latest.json").exists():
        try:
            summary = json.loads((out / "latest.json").read_text(encoding="utf-8"))
            latest_layer = summary.get("layer")
            if latest_layer not in LAYERS:
                issues.append("latest.json layer label invalid")
            missing = [k for k in REQUIRED_ITEMS if k not in (summary.get("items") or {})]
            if missing:
                issues.append(f"missing summary items: {missing}")
            if len(summary.get("items") or {}) != len(REQUIRED_ITEMS):
                issues.append(f"summary items must be exactly {len(REQUIRED_ITEMS)}")
            extra = sorted(set(summary) - allowed_top)
            if extra:
                issues.append(f"unallowlisted top-level fields in latest.json: {extra}")
        except Exception as exc:  # noqa: BLE001
            issues.append(f"latest.json invalid JSON: {type(exc).__name__}: {exc}")
    if (out / "summary_v2.json").exists():
        try:
            v2 = json.loads((out / "summary_v2.json").read_text(encoding="utf-8"))
            if v2.get("schema") != "quantlab.runtime_export.v2":
                issues.append("summary_v2.json schema invalid")
            extra2 = sorted(set(v2) - allowed_v2_top)
            if extra2:
                issues.append(f"unallowlisted top-level fields in summary_v2.json: {extra2}")
        except Exception as exc:  # noqa: BLE001
            issues.append(f"summary_v2.json invalid JSON: {type(exc).__name__}: {exc}")
    daily_dir = out / "daily"
    if daily_dir.exists():
        for p in sorted(daily_dir.glob("*.json")):
            try:
                ddata = json.loads(p.read_text(encoding="utf-8"))
                rel = str(p.relative_to(out))
                extra_d = sorted(set(ddata) - allowed_top)
                if extra_d:
                    issues.append(f"unallowlisted top-level fields in {rel}: {extra_d}")
                if ddata.get("layer") not in LAYERS:
                    issues.append(f"{rel} layer label invalid")
                if latest_layer is not None and ddata.get("layer") != latest_layer:
                    issues.append(f"{rel} layer {ddata.get('layer')!r} != latest.json layer {latest_layer!r}")
                missing_d = [k for k in REQUIRED_ITEMS if k not in (ddata.get("items") or {})]
                if missing_d:
                    issues.append(f"{rel} missing summary items: {missing_d}")
            except Exception as exc:  # noqa: BLE001
                issues.append(f"{p.name} invalid JSON: {type(exc).__name__}: {exc}")
    return {
        "schema": "quantlab.runtime_verify.v1",
        "ok": not issues,
        "issues": issues,
        "banned_content_hits": hits[:50],
        "n_banned_hits": len(hits),
        "files": files,
        "n_files": len(files),
        "total_bytes": total,
        "size_limits": {"per_file": MAX_FILE_BYTES, "total": MAX_TOTAL_BYTES},
        "screenshots_scanned": sum(1 for f in files if f["name"].startswith("screenshots/")),
    }


def summary_runtime_export(out_dir: Path | str = "docs/runtime") -> dict[str, Any]:
    p = Path(out_dir) / "latest.json"
    if not p.exists():
        return {"schema": "quantlab.runtime_summary.v1", "available": False, "out_dir": str(out_dir)}
    data = json.loads(p.read_text(encoding="utf-8"))
    return {
        "schema": "quantlab.runtime_summary.v1",
        "available": True,
        "layer": data.get("layer"),
        "generated_at": data.get("generated_at"),
        "data_version": data.get("data_version"),
        "trading_day": data.get("trading_day"),
        "health_overall": (data.get("items", {}).get("health_overall") or {}).get("value"),
        "items": data.get("items", {}),
    }


def diff_runtime_exports(left: Path | str, right: Path | str) -> dict[str, Any]:
    def _load(p: Path | str) -> dict[str, Any]:
        path = Path(p)
        if path.is_dir():
            path = path / "latest.json"
        return json.loads(path.read_text(encoding="utf-8"))

    a, b = _load(left), _load(right)
    changes = []
    keys = sorted(set(a.get("items") or {}) | set(b.get("items") or {}))
    for k in keys:
        va = (a.get("items") or {}).get(k, {}).get("value")
        vb = (b.get("items") or {}).get(k, {}).get("value")
        if va != vb:
            changes.append({"item": k, "left": va, "right": vb})
    meta_changes = {k: {"left": a.get(k), "right": b.get(k)} for k in ("layer", "data_version", "trading_day") if a.get(k) != b.get(k)}
    return {
        "schema": "quantlab.runtime_diff.v1",
        "left": str(left), "right": str(right),
        "identical": not changes and not meta_changes,
        "n_item_changes": len(changes),
        "item_changes": changes,
        "meta_changes": meta_changes,
    }


__all__ = [
    "LAYERS", "REQUIRED_ITEMS", "MAX_FILE_BYTES", "MAX_TOTAL_BYTES", "BANNED_PATTERNS",
    "export_runtime", "verify_runtime_export", "summary_runtime_export", "diff_runtime_exports",
]
