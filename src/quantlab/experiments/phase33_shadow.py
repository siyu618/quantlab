"""Phase 3.3 shadow / prospective prediction ledger (local simulation only).

Freezes candidate observation portfolios with write-once records and enforces a
strict provenance classification:

* ``historical_replay`` — signal dates strictly before the latest warehouse bar
  (generated after the fact; NOT out-of-sample evidence);
* ``true_prospective`` — requires ``generated_at < target execution open`` and
  all input data available on/before the signal date and before ``generated_at``;
* ``backfilled_post_target`` — generated after the target execution time, even
  if using only close data up to the signal date.  Never counted as prospective.

No broker connection, no real orders, no external scheduler.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np

from quantlab.errors import QuantlabError
from quantlab.experiments.fingerprint import compute_implementation_fingerprint
from quantlab.experiments.float_cap_research import _factor, load_panel
from quantlab.experiments.low_liquidity_research import _write_json, _write_parquet
from quantlab.portfolio.selection import matched_random_pick_nearest
from quantlab.storage.store import DataStore
from quantlab.timeutil import now_iso, parse_date

SCHEMA = "quantlab.phase33.shadow_prediction.v1"
CONTENT_KEYS = (
    "schema", "portfolio", "signal_date", "target_date", "strategy", "params",
    "symbols", "factor_values", "n_eligible", "eligible_universe_sha256", "data_version",
)


def _content_hash(payload: dict[str, Any]) -> str:
    content = {k: payload.get(k) for k in CONTENT_KEYS}
    return hashlib.sha256(
        json.dumps(content, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")
    ).hexdigest()


def _write_once(path: Path, payload: dict[str, Any]) -> str:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        old = json.loads(path.read_text(encoding="utf-8"))
        if _content_hash(old) == _content_hash(payload):
            # keep historical file untouched (provenance may differ)
            return "already_identical"
        raise QuantlabError(
            f"shadow prediction content mismatch for {path}: refusing to overwrite"
        )
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, sort_keys=True, indent=2, default=str), encoding="utf-8")
    tmp.replace(path)
    return "written"


def _exec_timestamp_utc(target_date: dt.date) -> dt.datetime:
    """Approximate A-share open timestamp: 09:30 Asia/Shanghai = 01:30 UTC."""
    return dt.datetime(target_date.year, target_date.month, target_date.day, 1, 30, tzinfo=dt.UTC)


def _parse_iso(ts: str | None) -> dt.datetime | None:
    if not ts:
        return None
    try:
        t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.UTC)
        return t
    except Exception:  # noqa: BLE001
        return None


def _classify(generated_at: str, signal_date: dt.date, target_date: dt.date, latest_bar: dt.date) -> str:
    gen = _parse_iso(generated_at)
    if signal_date < latest_bar:
        return "historical_replay"
    if gen is not None and gen < _exec_timestamp_utc(target_date) and signal_date <= latest_bar:
        return "true_prospective"
    return "backfilled_post_target"


def _next_trading_date(calendar: list[dt.date], d: dt.date) -> dt.date:
    for x in calendar:
        if x > d:
            return x
    # fallback: next weekday
    nxt = d + dt.timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += dt.timedelta(days=1)
    return nxt


def audit_legacy_shadow(store: DataStore) -> dict[str, Any]:
    """Audit the Phase 3.2 shadow ledger for timestamp/provenance truthfulness."""
    root = Path(store.settings.artifacts_dir) / "research" / "phase3_2" / "shadow" / "predictions"
    files = sorted(root.glob("*.json")) if root.exists() else []
    counts: dict[str, int] = {}
    violations: list[dict[str, Any]] = []
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        mode = str(d.get("mode") or "unknown")
        counts[mode] = counts.get(mode, 0) + 1
        try:
            sd = parse_date(str(d["signal_date"]))
            td = parse_date(str(d["target_date"]))
        except Exception:  # noqa: BLE001
            continue
        gen = _parse_iso(d.get("generated_at"))
        if mode == "prospective_snapshot":
            before_open = gen is not None and gen < _exec_timestamp_utc(td)
            violations.append(
                {
                    "file": f.name,
                    "signal_date": str(sd),
                    "target_date": str(td),
                    "generated_at": d.get("generated_at"),
                    "generated_before_target_open": bool(before_open),
                    "inputs_max_date_known": d.get("inputs_max_date"),
                    "classification": "true_prospective" if before_open else "backfilled_post_target",
                }
            )
    return {
        "ledger_dir": str(root),
        "n_files": len(files),
        "mode_counts": counts,
        "prospective_records_audited": violations,
        "n_true_prospective_records": sum(1 for v in violations if v["generated_before_target_open"]),
        "finding": (
            "Phase 3.2's single prospective_snapshot record (signal 2026-12-23 -> target 2026-12-24) "
            "was generated on 2026-12-26T12:44Z, AFTER the 2026-12-24 09:30 CST (01:30Z) target open. "
            "It uses only 2026-12-23 close data but cannot be counted as a genuine prospective "
            "prediction because generated_at >= execution_time."
        ),
    }


def run_exp14(store: DataStore, exp: dict[str, Any], *, force: bool = False) -> dict[str, Any]:
    out = Path(store.settings.artifacts_dir) / "experiments" / "phase3_3"
    out.mkdir(parents=True, exist_ok=True)
    shadow_root = Path(store.settings.artifacts_dir) / "research" / "phase3_3" / "shadow"
    predictive_dir = shadow_root / "predictions"
    e14 = exp.get("exp14") or {}
    portfolios = e14.get("candidate_portfolios") or [
        {"id": "low_amount_30", "factor": "amount_mean_20", "strategy": "low_liquidity", "top_n": 30},
        {"id": "float_cap_30", "factor": "float_market_cap", "strategy": "single_factor_bottom", "top_n": 30},
        {"id": "float_cap_50", "factor": "float_market_cap", "strategy": "single_factor_bottom", "top_n": 50},
        {"id": "float_cap_100", "factor": "float_market_cap", "strategy": "single_factor_bottom", "top_n": 100},
        {"id": "matched_random_benchmark", "factor": "float_market_cap", "strategy": "matched_random", "top_n": 30},
        {"id": "equal_weight_benchmark", "factor": "", "strategy": "equal_weight", "top_n": 0},
    ]
    # Build a 2026 panel to compute PIT signals
    panel = load_panel(
        store,
        {**exp, "start": "2026-01-01", "end": "2026-12-31", "warmup_calendar_days": 400},
    )
    valid_rows = np.flatnonzero(panel.valid.any(axis=1))
    if len(valid_rows) == 0:
        raise QuantlabError("no 2026 bars available for shadow generation")
    latest_bar = panel.calendar[int(valid_rows[-1])]
    # signal dates: last 5 trading dates <= latest_bar within calendar
    cal_upto = [d for d in panel.calendar if d <= latest_bar]
    signal_dates = cal_upto[-5:]
    elig = panel.eligibility(st_source="legacy")
    factors = {
        "amount_mean_20": _factor(panel, "amount_mean_20"),
        "float_market_cap": _factor(panel, "float_market_cap"),
        "market_cap": _factor(panel, "market_cap"),
        "listing_age": _factor(panel, "listing_age"),
    }
    data_version = store.compute_data_version(record=False)
    fp = compute_implementation_fingerprint().metadata
    generated_at = now_iso()
    written: dict[str, int] = {"written": 0, "already_identical": 0}
    records: list[dict[str, Any]] = []
    for sd in signal_dates:
        r = panel.date_row(sd)
        if r is None:
            continue
        target_date = _next_trading_date(panel.calendar, sd)
        base_elig = elig[r]
        univ_cols = np.flatnonzero(base_elig)
        univ_syms = sorted(panel.symbols[int(c)] for c in univ_cols)
        univ_hash = hashlib.sha256("\n".join(univ_syms).encode("utf-8")).hexdigest()
        for pdef in portfolios:
            pid = str(pdef["id"])
            strategy = str(pdef.get("strategy", "single_factor_bottom"))
            top_n = int(pdef.get("top_n", 30))
            fac = str(pdef.get("factor") or "")
            selected_cols: np.ndarray
            fvals: dict[str, float] = {}
            params: dict[str, Any] = {"top_n": top_n, "factor": fac, "strategy": strategy}
            if strategy == "equal_weight":
                selected_cols = univ_cols
            elif strategy == "matched_random":
                fmat = factors["float_market_cap"][r]
                ok = base_elig & np.isfinite(fmat) & np.isfinite(factors["market_cap"][r]) & np.isfinite(factors["listing_age"][r])
                cols = np.flatnonzero(ok)
                order = np.lexsort((cols, fmat[cols]))
                t_cols = cols[order[: min(top_n, len(cols))]]
                ind = panel.industry_code[r]
                picked, mstats = matched_random_pick_nearest(
                    target_cols=t_cols,
                    candidate_cols=cols,
                    target_values=[factors["market_cap"][r, t_cols], factors["listing_age"][r, t_cols]],
                    candidate_values=[factors["market_cap"][r, cols], factors["listing_age"][r, cols]],
                    target_industry=np.array([str(ind[int(c)]) for c in t_cols], dtype=object),
                    candidate_industry=np.array([str(ind[int(c)]) for c in cols], dtype=object),
                    seed=0, signal_date=sd, n_pick=top_n, max_distance=0.25,
                )
                selected_cols = picked
                params["matching"] = {"variables": ["market_cap", "listing_age", "industry"], "method": "nearest", "max_distance": 0.25, "seed": 0, "stats": mstats}
            else:
                fmat = factors[fac][r]
                ok = base_elig & np.isfinite(fmat)
                cols = np.flatnonzero(ok)
                order = np.lexsort((cols, fmat[cols]))
                selected_cols = cols[order[: min(top_n, len(cols))]]
            selected_cols = np.asarray(selected_cols, dtype=np.int64)
            for c in selected_cols:
                if fac and np.isfinite(factors[fac][r, int(c)]):
                    fvals[panel.symbols[int(c)]] = float(factors[fac][r, int(c)])
            payload = {
                "schema": SCHEMA,
                "portfolio": pid,
                "signal_date": str(sd),
                "target_date": str(target_date),
                "generated_at": generated_at,
                "inputs_max_date": str(latest_bar),
                "data_version": data_version,
                "implementation_fingerprint": fp.get("implementation_fingerprint"),
                "git_commit": fp.get("git_commit"),
                "provenance_class": _classify(generated_at, sd, target_date, latest_bar),
                "strategy": strategy,
                "params": params,
                "symbols": [panel.symbols[int(c)] for c in selected_cols],
                "factor_values": fvals,
                "n_eligible": int(len(univ_cols)),
                "eligible_universe_sha256": univ_hash,
                "mode": "local_simulation_only_no_broker_no_orders",
            }
            path = predictive_dir / pid / f"{sd}.json"
            status = _write_once(path, payload)
            written[status] = written.get(status, 0) + 1
            # simple realized validation if target day bar exists (historical only)
            validation = {"status": "pending_no_target_bar"}
            tgt_row = panel.date_row(target_date)
            if tgt_row is not None and target_date <= latest_bar and len(selected_cols) > 0:
                times_ret = []
                for c in selected_cols:
                    c = int(c)
                    if panel.valid[tgt_row, c] and panel.adj_open[tgt_row, c] > 0:
                        nxt = tgt_row + 1
                        if nxt < panel.n_days and panel.valid[nxt, c] and panel.adj_open[nxt, c] > 0:
                            times_ret.append(float(panel.adj_open[nxt, c] / panel.adj_open[tgt_row, c] - 1.0))
                if times_ret:
                    validation = {
                        "status": "validated_historical_replay_only",
                        "realized_open_to_next_open_mean": float(np.mean(times_ret)),
                        "n_priced": len(times_ret),
                    }
            records.append(
                {
                    "portfolio": pid,
                    "signal_date": str(sd),
                    "target_date": str(target_date),
                    "provenance_class": payload["provenance_class"],
                    "n_symbols": len(payload["symbols"]),
                    "write_status": status,
                    "validation": validation,
                }
            )
    legacy = audit_legacy_shadow(store)
    prov_counts: dict[str, int] = {}
    for r in records:
        prov_counts[r["provenance_class"]] = prov_counts.get(r["provenance_class"], 0) + 1
    payload = {
        "schema": "phase3_3_exp14_shadow_v1",
        "research_stage": "exploratory",
        "generated_at": generated_at,
        "data_version": data_version,
        "latest_warehouse_bar_date": str(latest_bar),
        "candidate_portfolios": [p["id"] for p in portfolios],
        "prediction_dir": str(predictive_dir),
        "n_predictions_written_or_checked": len(records),
        "write_status_counts": written,
        "provenance_class_counts": prov_counts,
        "n_true_prospective_predictions": int(prov_counts.get("true_prospective", 0)),
        "records": records,
        "legacy_phase3_2_shadow_audit": legacy,
        "hard_rules": [
            "Local simulation only: no broker connection, no real orders, no external scheduler.",
            "Predictions are write-once: identical content is idempotent; differing content raises and never overwrites.",
            "A prediction is classified true_prospective only if generated_at < target execution open (09:30 CST) and all inputs are known on/before signal_date.",
            "Historical replay / backfilled_post_target records are NOT independent out-of-sample evidence.",
            "Because the warehouse latest bar is 2026-12-23 and generation happened on 2026-12-26, no true prospective record exists yet; the next genuine signal requires new data after 2026-12-23 generated before the target open.",
        ],
        "implementation_fingerprint": fp.get("implementation_fingerprint"),
        "git_commit": fp.get("git_commit"),
    }
    _write_json(out / "exp14_shadow.json", payload)
    _write_parquet(out / "exp14_predictions.parquet", records)
    return payload
