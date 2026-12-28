"""Phase 3.5 shadow / prospective forward validation (local simulation only).

Writes write-once next-day target holdings for 8 candidates using the latest
closed legal warehouse data.  Provenance is classified strictly:

* ``true_prospective`` — ``generated_at < target execution open (09:30 CST)``
  and all inputs come from bars on/before the signal date;
* ``backfilled_post_target`` — generated after the target open even if only
  past close data was used (never counted as prospective);
* ``historical_replay`` — signal date strictly before the latest warehouse bar.

Never connects to a broker, never places orders, never overwrites an existing
prediction with different content, and never fakes timestamps.  As of
2026-12-28 the latest warehouse bar is 2026-12-23 (target 2026-12-24 already
passed), so true prospective count remains 0.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl

from quantlab.errors import QuantlabError
from quantlab.experiments.fingerprint import compute_implementation_fingerprint
from quantlab.timeutil import now_iso, parse_date

SHADOW_REL = "research/phase3_5/shadow"
SCHEMA = "quantlab.phase35.shadow_prediction.v1"
CONTENT_KEYS = (
    "schema", "candidate_id", "signal_date", "target_date", "model_version", "strategy",
    "symbols", "weights", "scores", "n_eligible", "eligible_universe_sha256",
    "input_cutoff", "data_version", "observation_only", "bias_audit_gate",
)

CANDIDATES = [
    {
        "id": "low_amount_30",
        "description": "Top-30 lowest 20d average amount (formal candidate if bias audit passes)",
        "formal": True,
        "observation_only": False,
        "kind": "factor",
        "factor": "amount_mean_20",
        "direction": "asc",
        "top_n": 30,
    },
    {
        "id": "float_cap_30",
        "description": "Top-30 smallest float market cap (bias diagnostic; observation-only)",
        "formal": False,
        "observation_only": True,
        "kind": "factor",
        "factor": "float_market_cap",
        "direction": "asc",
        "top_n": 30,
    },
    {
        "id": "float_cap_50",
        "description": "Top-50 smallest float market cap (bias diagnostic; observation-only)",
        "formal": False,
        "observation_only": True,
        "kind": "factor",
        "factor": "float_market_cap",
        "direction": "asc",
        "top_n": 50,
    },
    {
        "id": "family_equal_multi_factor_30",
        "description": "Walk-forward C3 family-equal-weight combined score top-30",
        "formal": True,
        "observation_only": False,
        "kind": "c3_alpha",
        "top_n": 30,
    },
    {
        "id": "ridge_multi_factor_30",
        "description": "Walk-forward D2 Ridge multi-factor model top-30 (retrained frozen payload)",
        "formal": True,
        "observation_only": False,
        "kind": "ridge",
        "top_n": 30,
    },
    {
        "id": "risk_constrained_multi_factor_30",
        "description": "Fixed C3 alpha + risk-constrained optimization (E7)",
        "formal": True,
        "observation_only": False,
        "kind": "risk_constrained",
        "top_n": 30,
    },
    {
        "id": "cost_optimized_multi_factor_30",
        "description": "Fixed C3 alpha + transaction-cost-aware optimization (E8)",
        "formal": True,
        "observation_only": False,
        "kind": "cost_optimized",
        "top_n": 30,
    },
    {
        "id": "random_benchmark_30",
        "description": "Deterministic random 30-name benchmark seeded by signal date",
        "formal": False,
        "observation_only": True,
        "kind": "random",
        "top_n": 30,
    },
]


def shadow_root(store: Any) -> Path:
    return Path(store.settings.artifacts_dir) / SHADOW_REL


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str),
        encoding="utf-8",
    )
    tmp.replace(path)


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
            return "already_identical"
        raise QuantlabError(f"shadow prediction content mismatch at {path}: refusing to overwrite")
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, default=str), encoding="utf-8")
    tmp.replace(path)
    return "written"


def _exec_timestamp_utc(target_date: dt.date) -> dt.datetime:
    return dt.datetime(target_date.year, target_date.month, target_date.day, 1, 30, tzinfo=dt.UTC)


def _parse_iso(ts: str | None) -> dt.datetime | None:
    if not ts:
        return None
    try:
        t = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=dt.UTC)
        return t
    except Exception:  # noqa: BLE001
        return None


def _classify(generated_at: str, signal_date: dt.date, target_date: dt.date, latest_bar: dt.date) -> str:
    if signal_date < latest_bar:
        return "historical_replay"
    gen = _parse_iso(generated_at)
    if gen is not None and gen < _exec_timestamp_utc(target_date) and signal_date <= latest_bar:
        return "true_prospective"
    return "backfilled_post_target"


def _next_trading_date(calendar: list[dt.date], d: dt.date) -> dt.date:
    for x in calendar:
        if x > d:
            return x
    # fallback next weekday if calendar does not extend
    nxt = d + dt.timedelta(days=1)
    while nxt.weekday() >= 5:
        nxt += dt.timedelta(days=1)
    return nxt


def init_shadow(store: Any) -> dict[str, Any]:
    root = shadow_root(store)
    for sub in ("predictions", "universe_snapshots", "validations", "models"):
        (root / sub).mkdir(parents=True, exist_ok=True)
    manifest = {
        "schema": "quantlab.phase35.shadow_manifest.v1",
        "created_at": now_iso(),
        "mode": "local_simulation_only_no_broker_no_orders_no_external_scheduler",
        "candidates": CANDIDATES,
        "hard_rules": [
            "Write-once predictions; differing content raises and never overwrites.",
            "true_prospective requires generated_at < target execution open (09:30 CST) and inputs available on/before signal_date.",
            "Formal candidates must pass required bias audit; failing/diagnostic candidates are observation-only.",
            "No broker connection, no real orders, no installed timers.",
        ],
    }
    _write_json(root / "manifest.json", manifest)
    return manifest


def _audit_gate(store: Any, factor_ids: list[str]) -> dict[str, Any]:
    scr = Path(store.settings.artifacts_dir) / "research" / "phase3_5" / "factor_screening.json"
    if not scr.exists():
        return {"status": "audit_artifact_missing", "passes_required_audit": False, "factors": factor_ids}
    data = json.loads(scr.read_text(encoding="utf-8"))
    metrics = data.get("factor_metrics") or {}
    barred = set((data.get("bias_audit") or {}).get("barred_factors") or [])
    fails = []
    for f in factor_ids:
        m = metrics.get(f) or {}
        if f in barred or m.get("eligible_for_formal_alpha") is False:
            fails.append(f)
        if not m:
            fails.append(f"{f}:missing_screening")
    return {
        "status": "pass" if not fails else "fail",
        "passes_required_audit": not fails,
        "factors": factor_ids,
        "failed_factors": fails,
        "checked_artifact": str(scr),
    }


def _eligible_columns(panel: Any, row: int) -> np.ndarray:
    return np.asarray(panel.eligibility(st_source="legacy")[row], dtype=bool)


def _factor_row(panel: Any, factor: str, row: int) -> np.ndarray:
    dense = panel.factor_dense(factor, window_mode="trading_days", max_calendar_span=None)
    return dense[row].astype(np.float64)


def _top_equal_weights(cols: np.ndarray, symbols: list[str], top_n: int, cash_reserve: float = 0.01, max_weight: float = 0.10) -> dict[str, float]:
    if len(cols) == 0:
        return {}
    k = min(top_n, len(cols))
    w = min(max_weight, (1.0 - cash_reserve) / k)
    return {symbols[int(c)]: float(w) for c in cols[:k]}


def _combine_c3_today(
    store: Any,
    panel: Any,
    row: int,
    signal_date: dt.date,
    eligible: np.ndarray,
) -> tuple[np.ndarray, list[str], dict[str, Any]]:
    from quantlab.alpha.base import AlphaDataset
    from quantlab.alpha.weighting import combine_weighted_scores

    wf_path = Path(store.settings.artifacts_dir) / "experiments" / "phase3_5" / "matrix" / "walkforward" / "C3_family_equal_weight.json"
    if not wf_path.exists():
        raise QuantlabError("C3 walk-forward model artifact missing")
    wf = json.loads(wf_path.read_text(encoding="utf-8"))
    last = wf["windows"][-1]
    factors = list(last["selected_factors"])
    weights = {f: float(last["weights"].get(f, 0.0)) for f in factors}
    directions = {f: int(last["directions"].get(f, 1)) for f in factors}
    feats: dict[str, np.ndarray] = {}
    for f in factors:
        try:
            feats[f] = _factor_row(panel, f, row).reshape(1, -1).astype(np.float32)
        except Exception:  # noqa: BLE001
            feats[f] = np.full((1, panel.n_syms), np.nan, dtype=np.float32)
    ds = AlphaDataset(
        dates=[signal_date],
        symbols=list(panel.symbols),
        features=feats,
        eligible=eligible.reshape(1, -1),
        forward_return=np.zeros((1, panel.n_syms), dtype=np.float32),
        rows=np.array([row], dtype=np.int64),
        horizon=5,
    )
    scores = combine_weighted_scores(ds, 0, factors, weights, directions, transform="zscore")
    model_snapshot = {
        "model_id": "C3_family_equal_weight",
        "window_id": last.get("window_id"),
        "selected_factors": factors,
        "weights": weights,
        "directions": directions,
        "test_end": last.get("split", {}).get("test_end"),
    }
    return scores, factors, model_snapshot


def generate_shadow(
    store: Any,
    *,
    as_of_date: dt.date | None = None,
    force: bool = False,
) -> dict[str, Any]:
    from quantlab.alpha.base import AlphaDataset
    from quantlab.alpha.ml import MLAlphaModel
    from quantlab.data.remediation import load_overlay
    from quantlab.experiments.low_liquidity_research import (
        load_research_panel,
    )
    from quantlab.experiments.phase35_alpha_pipeline import CACHE_DIR, RISK_CACHE
    from quantlab.optimization import RiskConstrainedAlphaOptimizer, TransactionCostAwareOptimizer
    from quantlab.optimization.base import OptimizationProblem, PortfolioConstraints
    from quantlab.optimization.cost_model import TransactionCostModel
    from quantlab.risk.base import RiskModelSpec
    from quantlab.risk.exposures import ExposurePanel, compute_exposures
    from quantlab.risk.factor_risk import (
        FactorHistory,
        fit_risk_model_from_history,
    )

    root = shadow_root(store)
    init_shadow(store)
    overlay_path = Path(store.settings.artifacts_dir) / "research" / "phase3_5" / "remediation" / "float_shares_remediated.parquet"
    overlay = load_overlay(overlay_path) if overlay_path.exists() else None
    # latest closed legal data date
    bars_latest = store.read_dataset("stock_bars").select(pl.col("date").max()).item()
    if not isinstance(bars_latest, dt.date):
        raise QuantlabError("no stock_bars rows for shadow generation")
    signal_date = as_of_date or bars_latest
    if signal_date > bars_latest:
        raise QuantlabError(f"signal_date {signal_date} is after latest legal warehouse bar {bars_latest}")
    cal_frame = store.read_dataset("trade_calendar")
    calendar = sorted(d for d in cal_frame["trade_date"].to_list() if isinstance(d, dt.date))
    target_date = _next_trading_date(calendar, signal_date)
    generated_at = now_iso()
    provenance = _classify(generated_at, signal_date, target_date, bars_latest)
    data_version = store.compute_data_version(record=False)
    fp = compute_implementation_fingerprint().metadata
    print(f"[shadow] signal={signal_date} target={target_date} latest_bar={bars_latest} generated_at={generated_at} class={provenance}", flush=True)
    panel = load_research_panel(
        store,
        start_date=dt.date(2026, 1, 1),
        end_date=signal_date,
        warmup_calendar_days=400,
        label_buffer_days=10,
        float_shares_overlay=overlay,
        progress=lambda m: print(f"[shadow:{m}]", flush=True),
    )
    row = panel.date_row(signal_date)
    if row is None:
        raise QuantlabError(f"signal_date {signal_date} missing from research panel calendar")
    eligible = _eligible_columns(panel, int(row))
    symbols = list(panel.symbols)
    elig_cols = np.flatnonzero(eligible)
    if len(elig_cols) == 0:
        raise QuantlabError("empty eligible universe at signal date")
    univ_syms = sorted(symbols[int(c)] for c in elig_cols)
    univ_hash = hashlib.sha256("\n".join(univ_syms).encode("utf-8")).hexdigest()
    # snapshot frame
    snap_rows = []
    for c in elig_cols:
        snap_rows.append({"symbol": symbols[int(c)], "eligible": True})
    snap_path = root / "universe_snapshots" / f"{signal_date}.parquet"
    if not snap_path.exists():
        pl.DataFrame(snap_rows).write_parquet(snap_path)
    # factor rows (shared)
    factor_rows: dict[str, np.ndarray] = {}

    def _frow(f: str) -> np.ndarray:
        if f not in factor_rows:
            factor_rows[f] = _factor_row(panel, f, int(row))
        return factor_rows[f]

    predictions: dict[str, dict[str, Any]] = {}
    model_snapshots: dict[str, Any] = {}
    # shared C3 alpha (may fail if artifacts missing)
    c3_scores = None
    c3_factors: list[str] = []
    c3_snapshot = None
    try:
        c3_scores, c3_factors, c3_snapshot = _combine_c3_today(store, panel, int(row), signal_date, eligible)
        model_snapshots["C3_family_equal_weight"] = c3_snapshot
    except Exception as exc:  # noqa: BLE001
        print(f"[shadow] C3 alpha unavailable: {exc}", flush=True)
    # shared risk forecast / history for optimizer candidates
    forecast = None
    risk_error = None
    exposures_combined = None
    factor_history = None
    try:
        if RISK_CACHE.exists() and (RISK_CACHE / "style.npy").exists() and (RISK_CACHE / "factor_history.npz").exists():
            meta = json.loads((RISK_CACHE / "meta.json").read_text(encoding="utf-8"))
            if list(meta.get("symbols") or []) != list(panel.symbols):
                raise QuantlabError("risk cache symbols do not match current shadow panel symbols")
            cached_dates = [dt.date.fromisoformat(x) for x in meta["dates"]]
            style_names = tuple(meta["style_names"])
            ind_names = tuple(meta["industry_names"])
            style_cached = np.load(RISK_CACHE / "style.npy")
            ind_cached = np.load(RISK_CACHE / "industry.npy")
            tc26 = panel.calendar
            # weekly signal dates after cached last date, plus signal_date
            pairs = _weekly_pairs(tc26, cached_dates[-1] + dt.timedelta(days=1), signal_date)
            new_dates = sorted(set([d for d in pairs if d in panel.date_to_row and d > cached_dates[-1]] + [signal_date]))
            ep_new = compute_exposures(panel, new_dates, spec=RiskModelSpec())
            if ep_new.symbols != list(panel.symbols):
                raise QuantlabError("risk exposure symbol mismatch")
            # align new exposure columns to the cached names (sector frequency
            # selection depends on the reference date; align by name, zero-fill
            # cached sectors absent from the new snapshot)
            n_new = len(new_dates)
            style_new_aligned = np.zeros((n_new, panel.n_syms, len(style_names)), dtype=np.float32)
            for j, sname in enumerate(style_names):
                if sname in ep_new.style_names:
                    style_new_aligned[:, :, j] = ep_new.style[:, :, ep_new.style_names.index(sname)]
            ind_new_aligned = np.zeros((n_new, panel.n_syms, len(ind_names)), dtype=np.float32)
            for j, iname in enumerate(ind_names):
                if iname in ep_new.industry_names:
                    ind_new_aligned[:, :, j] = ep_new.industry[:, :, ep_new.industry_names.index(iname)]
            all_dates = cached_dates + new_dates
            style_all = np.concatenate([style_cached, style_new_aligned], axis=0)
            ind_all = np.concatenate([ind_cached, ind_new_aligned], axis=0)
            exposures_combined = ExposurePanel(
                dates=all_dates,
                symbols=list(panel.symbols),
                style_names=style_names,
                style=style_all,
                industry_names=ind_names,
                industry=ind_all,
                industry_labels=meta.get("industry_labels", {}),
                missing_rates=meta.get("missing_rates", {}),
                meta=meta.get("meta", {}),
            )
            fh = np.load(RISK_CACHE / "factor_history.npz", allow_pickle=True)
            h_dates = [dt.date.fromisoformat(str(x)) for x in fh["dates"].tolist()]
            h_names = tuple(str(x) for x in fh["factor_names"].tolist())
            h_fr = fh["factor_returns"].astype(np.float64)
            h_res = fh["residuals"].astype(np.float32)
            h_rc = [int(x) for x in fh["row_counts"].tolist()]
            # extend factor history with new exposure dates after the last cached date
            prev_date = cached_dates[-1]
            for d_cur in new_dates:
                if d_cur <= prev_date:
                    continue
                rp = panel.date_row(prev_date)
                rc = panel.date_row(d_cur)
                if rp is None or rc is None or rc <= rp:
                    prev_date = d_cur
                    continue
                y = _period_returns_panel(panel, int(rp), int(rc))
                X = np.hstack([np.ones((panel.n_syms, 1)), exposures_combined.matrix(prev_date)])
                ok = np.isfinite(y) & (panel.tradable[int(rp)] | panel.tradable[int(rc)])
                idx = np.flatnonzero(ok)
                if len(idx) >= max(100, len(h_names) * 3):
                    xm = X[idx]
                    ym = y[idx]
                    gram = xm.T @ xm + 1e-8 * np.eye(len(h_names))
                    try:
                        f = np.linalg.solve(gram, xm.T @ ym)
                    except np.linalg.LinAlgError:
                        f, *_ = np.linalg.lstsq(xm, ym, rcond=None)
                    resid = np.full(panel.n_syms, np.nan, dtype=np.float32)
                    resid[idx] = (ym - xm @ f).astype(np.float32)
                    h_dates.append(d_cur)
                    h_fr = np.vstack([h_fr, f[None, :]])
                    h_res = np.vstack([h_res, resid[None, :].astype(np.float32)])
                    h_rc.append(int(len(idx)))
                prev_date = d_cur
            factor_history = FactorHistory(dates=h_dates, factor_names=h_names, factor_returns=h_fr, residuals=h_res, row_counts=h_rc)
            forecast = fit_risk_model_from_history(
                factor_history, exposures_combined, signal_date, spec=RiskModelSpec(), factor_cov_method="ledoit_wolf"
            )
        else:
            risk_error = "risk cache missing (run Group E first)"
    except Exception as exc:  # noqa: BLE001
        risk_error = f"{type(exc).__name__}: {exc}"
        print(f"[shadow] risk forecast unavailable: {risk_error}", flush=True)

    def _make_prediction(cid: str, spec: dict[str, Any], symbols_sel: list[str], weights: dict[str, float], scores: dict[str, float], factor_vals: dict[str, float], model_version: str, model_snapshot: dict[str, Any] | None, bias_gate: dict[str, Any], obs_only: bool) -> dict[str, Any]:
        payload = {
            "schema": SCHEMA,
            "candidate_id": cid,
            "description": spec["description"],
            "strategy": spec["kind"],
            "signal_date": str(signal_date),
            "target_date": str(target_date),
            "generated_at": generated_at,
            "execution_time": _exec_timestamp_utc(target_date).isoformat(),
            "provenance_class": provenance,
            "input_cutoff": str(bars_latest),
            "inputs_max_date": str(bars_latest),
            "data_version": data_version,
            "implementation_fingerprint": fp.get("implementation_fingerprint"),
            "git_commit": fp.get("git_commit"),
            "model_version": model_version,
            "model_snapshot": model_snapshot,
            "bias_audit_gate": bias_gate,
            "observation_only": bool(obs_only),
            "formal_candidate": bool(spec.get("formal") and not obs_only),
            "n_eligible": int(len(elig_cols)),
            "eligible_universe_sha256": univ_hash,
            "symbols": symbols_sel,
            "weights": weights,
            "scores": scores,
            "factor_values": factor_vals,
            "data_cutoff": str(bars_latest),
            "target_execution_date": str(target_date),
            "prediction": {
                "candidate_id": cid,
                "strategy": spec["kind"],
                "symbols": symbols_sel,
                "scores": scores,
            },
            "target_weights": weights,
            "expected_cost": {
                "value": None,
                "method": "not_estimable_without_prior_holdings",
                "note": "no prior holdings/turnover in single-signal write-once ledger; not fabricated",
            },
            "realized_execution": None,
            "realized_return": None,
            "classification": "TRUE_PROSPECTIVE" if provenance == "true_prospective" else "BACKFILLED",
            "mode": "local_simulation_only_no_broker_no_orders",
            "notes": [
                "Write-once prediction; content identical re-generation is idempotent, differing content is rejected.",
                "true_prospective requires generated_at < target execution open and inputs on/before signal_date.",
                f"Provenance class computed from real generated_at={generated_at}, target execution={_exec_timestamp_utc(target_date).isoformat()}, latest_bar={bars_latest}.",
            ],
        }
        return payload

    for spec in CANDIDATES:
        cid = spec["id"]
        kind = spec["kind"]
        try:
            if kind == "factor":
                f = spec["factor"]
                vals = _frow(f)
                ok = eligible & np.isfinite(vals)
                cols = np.flatnonzero(ok)
                if spec["direction"] == "asc":
                    order = cols[np.lexsort((cols, vals[cols]))]
                else:
                    order = cols[np.lexsort((cols, -vals[cols]))]
                sel = order[: spec["top_n"]]
                weights = _top_equal_weights(sel, symbols, spec["top_n"])
                syms = list(weights.keys())
                scores = {symbols[int(c)]: float(vals[int(c)]) for c in sel}
                fvals = {symbols[int(c)]: float(vals[int(c)]) for c in sel}
                gate = _audit_gate(store, [f])
                if cid.startswith("float_cap"):
                    gate = {**gate, "status": "bias_diagnostic", "passes_required_audit": False, "note": "min float cap diagnostic; remediation overlay is estimated, never official; observation-only"}
                    obs = True
                else:
                    obs = bool(spec["observation_only"] or not gate.get("passes_required_audit", False))
                model_snapshot = {"model_id": f"factor_{f}", "factor": f, "factor_version": "registry", "direction": spec["direction"], "top_n": spec["top_n"]}
                model_version = f"{f}:v1.0.0"
                payload = _make_prediction(cid, spec, syms, weights, scores, fvals, model_version, model_snapshot, gate, obs)
            elif kind == "random":
                rng = np.random.default_rng(int(signal_date.toordinal()))
                perm = rng.permutation(len(elig_cols))
                sel = elig_cols[perm[: min(spec["top_n"], len(perm))]]
                weights = _top_equal_weights(sel, symbols, spec["top_n"])
                syms = list(weights.keys())
                gate = {"status": "benchmark_only", "passes_required_audit": False, "factors": []}
                payload = _make_prediction(
                    cid, spec, syms, weights, {}, {}, "random_seed_date_v1",
                    {"model_id": "random_benchmark", "seed": "signal_date_ordinal", "top_n": spec["top_n"]},
                    gate, True,
                )
            elif kind == "c3_alpha":
                if c3_scores is None:
                    raise QuantlabError("C3 model missing")
                ok = eligible & np.isfinite(c3_scores)
                cols = np.flatnonzero(ok)
                order = cols[np.lexsort((cols, -c3_scores[cols]))][: spec["top_n"]]
                weights = _top_equal_weights(order, symbols, spec["top_n"])
                syms = list(weights.keys())
                scores = {symbols[int(c)]: float(c3_scores[int(c)]) for c in order}
                gate = _audit_gate(store, c3_factors)
                obs = bool(spec["observation_only"] or not gate.get("passes_required_audit", False))
                mv = f"C3_family_equal_weight:wf_window_{c3_snapshot.get('window_id')}"
                payload = _make_prediction(cid, spec, syms, weights, scores, {}, mv, c3_snapshot, gate, obs)
            elif kind == "ridge":
                wf_path = Path(store.settings.artifacts_dir) / "experiments" / "phase3_5" / "matrix" / "walkforward" / "D2_ridge.json"
                if not wf_path.exists():
                    raise QuantlabError("D2 ridge walk-forward artifact missing")
                wf = json.loads(wf_path.read_text(encoding="utf-8"))
                last = wf["windows"][-1]
                feature_names = list(last["parameters"].get("feature_names") or last["selected_factors"])
                # build training dataset from cached features/risk/mkt state
                idx_path = CACHE_DIR / "index.json"
                cache_idx = json.loads(idx_path.read_text(encoding="utf-8"))
                d_dates = [dt.date.fromisoformat(x) for x in cache_idx["dates"]]
                d_rows = np.asarray(cache_idx["rows"], dtype=np.int64)
                d_syms = list(np.load(CACHE_DIR / "symbols.npy", allow_pickle=True).tolist())
                if d_syms != symbols:
                    raise QuantlabError("cached dataset symbols differ from shadow panel symbols")
                feas = {}
                style_meta = json.loads((RISK_CACHE / "meta.json").read_text(encoding="utf-8")) if (RISK_CACHE / "meta.json").exists() else {}
                style_names = list(style_meta.get("style_names") or [])
                style_arr = np.load(RISK_CACHE / "style.npy") if (RISK_CACHE / "style.npy").exists() else None
                mkt_npz = np.load(RISK_CACHE / "mkt_state.npz", allow_pickle=True) if (RISK_CACHE / "mkt_state.npz").exists() else None
                for fn in feature_names:
                    if fn.startswith("risk_") and style_arr is not None:
                        sn = fn[len("risk_"):]
                        if sn in style_names:
                            feas[fn] = style_arr[:, :, style_names.index(sn)].astype(np.float32)
                    elif fn.startswith("mkt_") and mkt_npz is not None:
                        if fn in mkt_npz.files:
                            feas[fn] = mkt_npz[fn].astype(np.float32)
                    elif (CACHE_DIR / f"{fn}.npy").exists():
                        feas[fn] = np.load(CACHE_DIR / f"{fn}.npy").astype(np.float32)
                elig_train = np.load(RISK_CACHE / "dataset_eligible.npy") if (RISK_CACHE / "dataset_eligible.npy").exists() else np.load(CACHE_DIR / "weekly_fwd_h5.npy") * 0 + True
                fwd_train = np.load(CACHE_DIR / "weekly_fwd_h5.npy").astype(np.float32)
                ds_train = AlphaDataset(
                    dates=d_dates, symbols=d_syms, features=feas, eligible=elig_train.astype(bool),
                    forward_return=fwd_train, rows=d_rows, horizon=5,
                )
                split_info = last["split"]
                t_lo = dt.date.fromisoformat(split_info["train_start"])
                t_hi = dt.date.fromisoformat(split_info["train_end"])
                cutoff = int(split_info["label_cutoff_row"])
                train_idx = np.array([i for i, d in enumerate(d_dates) if t_lo <= d <= t_hi and int(d_rows[i]) + 5 <= cutoff], dtype=np.int64)
                v_lo = split_info.get("valid_start")
                v_hi = split_info.get("valid_end")
                valid_idx = np.array([i for i, d in enumerate(d_dates) if v_lo and v_hi and dt.date.fromisoformat(v_lo) <= d <= dt.date.fromisoformat(v_hi) and int(d_rows[i]) + 5 <= cutoff], dtype=np.int64)
                model = MLAlphaModel("ridge", feature_names=feature_names, label_type="excess_return", params=last["parameters"].get("params") or {})
                model.fit(ds_train, train_idx, label_cutoff_row=cutoff, validation_idx=valid_idx if len(valid_idx) else None, feature_names=feature_names)
                # build today's features
                feas_today = {}
                ep_today = compute_exposures(panel, [signal_date], spec=RiskModelSpec())
                for fn in feature_names:
                    if fn.startswith("risk_"):
                        sn = fn[len("risk_"):]
                        if sn in ep_today.style_names:
                            feas_today[fn] = ep_today.style[:, :, ep_today.style_names.index(sn)].astype(np.float32)
                        else:
                            feas_today[fn] = np.zeros((1, panel.n_syms), dtype=np.float32)
                    elif fn.startswith("mkt_"):
                        mstate = _market_state_today(panel, int(row))
                        feas_today[fn] = np.full((1, panel.n_syms), mstate["mkt_ret_20" if fn == "mkt_ret_20" else "mkt_vol_20"], dtype=np.float32)
                    else:
                        try:
                            feas_today[fn] = _frow(fn).reshape(1, -1).astype(np.float32)
                        except Exception:  # noqa: BLE001
                            feas_today[fn] = np.full((1, panel.n_syms), np.nan, dtype=np.float32)
                ds_today = AlphaDataset(
                    dates=[signal_date], symbols=symbols, features=feas_today,
                    eligible=eligible.reshape(1, -1), forward_return=np.zeros((1, panel.n_syms), dtype=np.float32),
                    rows=np.array([row], dtype=np.int64), horizon=5,
                )
                scores_arr = model.predict(ds_today, np.array([0], dtype=np.int64))[0]
                ok = eligible & np.isfinite(scores_arr)
                cols = np.flatnonzero(ok)
                order = cols[np.lexsort((cols, -scores_arr[cols]))][: spec["top_n"]]
                weights = _top_equal_weights(order, symbols, spec["top_n"])
                syms = list(weights.keys())
                scores = {symbols[int(c)]: float(scores_arr[int(c)]) for c in order}
                selected_factors = [f for f in feature_names if not f.startswith(("risk_", "mkt_"))]
                gate = _audit_gate(store, selected_factors)
                obs = bool(spec["observation_only"] or not gate.get("passes_required_audit", False))
                payload_model = model.to_dict()
                model_snapshots["D2_ridge"] = {"model_id": "D2_ridge", "window_id": last.get("window_id"), "payload": payload_model}
                mv = f"D2_ridge:wf_window_{last.get('window_id')}:{model.model_hash_}"
                payload = _make_prediction(cid, spec, syms, weights, scores, {}, mv, {"model_id": "D2_ridge", "model_hash": model.model_hash_, "feature_names": feature_names, "train_window": [split_info["train_start"], split_info["train_end"]]}, gate, obs)
            elif kind in ("risk_constrained", "cost_optimized"):
                if c3_scores is None:
                    raise QuantlabError("C3 model missing")
                if forecast is None:
                    raise QuantlabError(f"risk forecast unavailable: {risk_error}")
                ok = eligible & np.isfinite(c3_scores)
                cols = np.flatnonzero(ok)
                order = cols[np.lexsort((cols, -c3_scores[cols]))]
                cand = order[: min(50, len(order))].copy()
                fc = forecast.subset(cand)
                tradeable = panel.tradable[int(row)][cand].astype(bool)
                lo = max(0, int(row) - 19)
                amt = panel.amount[lo : int(row) + 1, cand].astype(np.float64)
                amt = np.where(np.isfinite(amt) & (amt > 0), amt, np.nan)
                with np.errstate(all="ignore"):
                    adv = np.nanmean(amt, axis=0)
                adv = np.where(np.isfinite(adv), adv, 0.0)
                if kind == "risk_constrained":
                    cons = PortfolioConstraints(max_weight=0.10, min_positions=10, cash_reserve=0.01, max_portfolio_vol=0.35, allow_fallback=True)
                    opt = RiskConstrainedAlphaOptimizer()
                    turnover_av = 0.0
                    cm = None
                else:
                    cons = PortfolioConstraints(max_weight=0.10, min_positions=10, cash_reserve=0.01, allow_fallback=True)
                    opt = TransactionCostAwareOptimizer()
                    turnover_av = 0.01
                    cm = TransactionCostModel(commission_rate=0.0003, min_commission=5.0, stamp_duty_rate=0.0005, transfer_fee_rate=0.00001, slippage_bps=5.0, capital=1_000_000.0)
                problem = OptimizationProblem(
                    symbols=[symbols[int(c)] for c in cand],
                    alpha=c3_scores[cand],
                    forecast=fc,
                    prev_weights=np.zeros(len(cand)),
                    constraints=cons,
                    tradeable_mask=tradeable,
                    adv20=adv,
                    capital=1_000_000.0,
                    risk_aversion=1.0,
                    turnover_aversion=turnover_av,
                    cost_model=cm,
                )
                res = opt.optimize(problem)
                weights = {s: float(w) for s, w in zip(problem.symbols, res.weights, strict=True) if w > 1e-8}
                syms = list(weights.keys())
                scores = {symbols[int(c)]: float(c3_scores[int(c)]) for c in cand}
                gate = _audit_gate(store, c3_factors)
                obs = bool(spec["observation_only"] or not gate.get("passes_required_audit", False))
                model_snapshot = {
                    "model_id": cid,
                    "method": kind,
                    "optimizer_status": res.status,
                    "fallback_used": res.fallback_used,
                    "constraints": {
                        "max_weight": cons.max_weight,
                        "min_positions": cons.min_positions,
                        "cash_reserve": cons.cash_reserve,
                        "max_portfolio_vol": cons.max_portfolio_vol,
                    },
                    "risk_model": "lightweight_style_factor_model_PIT_weekly",
                    "alpha_model": c3_snapshot,
                    "risk_forecast_date": str(signal_date),
                    "risk_diagnostics": {
                        "factor_cov": forecast.diagnostics.get("factor_cov"),
                        "specific": forecast.diagnostics.get("specific"),
                        "history_weeks_total": forecast.diagnostics.get("history_weeks_total"),
                    },
                }
                mv = f"{cid}:p3.5:v1"
                payload = _make_prediction(cid, spec, syms, weights, scores, {}, mv, model_snapshot, gate, obs)
            else:
                raise QuantlabError(f"unknown shadow candidate kind {kind}")
            path = root / "predictions" / cid / f"{signal_date}.json"
            status = _write_once(path, payload)
            predictions[cid] = {
                "path": str(path),
                "write_status": status,
                "n_symbols": len(payload["symbols"]),
                "provenance_class": payload["provenance_class"],
                "observation_only": payload["observation_only"],
                "formal_candidate": payload["formal_candidate"],
                "bias_audit_gate": payload["bias_audit_gate"].get("status"),
                "model_version": payload["model_version"],
            }
            print(f"[shadow] {cid}: {status} n={len(payload['symbols'])} obs_only={payload['observation_only']}", flush=True)
        except Exception as exc:  # noqa: BLE001
            predictions[cid] = {"status": "failed_pending", "error": f"{type(exc).__name__}: {exc}"}
            print(f"[shadow] ERROR {cid}: {type(exc).__name__}: {exc}", flush=True)
    # model snapshots write-once-ish (record versions; overwrite only identical? save)
    if model_snapshots:
        ms_path = root / "models" / f"{signal_date}.json"
        if not ms_path.exists():
            _write_json(ms_path, model_snapshots)
    summary = {
        "schema": "quantlab.phase35.shadow_generation.v1",
        "generated_at": generated_at,
        "signal_date": str(signal_date),
        "target_date": str(target_date),
        "latest_warehouse_bar": str(bars_latest),
        "provenance_class": provenance,
        "data_version": data_version,
        "implementation_fingerprint": fp.get("implementation_fingerprint"),
        "n_candidates_requested": len(CANDIDATES),
        "n_predictions_ok": sum(1 for v in predictions.values() if "path" in v),
        "predictions": predictions,
        "risk_forecast_available": forecast is not None,
        "risk_error": risk_error,
        "true_prospective": provenance == "true_prospective",
        "note": (
            "This generation ran at real wall-clock generated_at; because the latest legal bar is "
            f"{bars_latest} and target {target_date} open already passed before generation, the record is "
            f"classified {provenance} and does NOT count as true prospective evidence."
            if provenance != "true_prospective"
            else "Generation occurred before target open; classified true_prospective."
        ),
    }
    _write_json(root / "latest_generation.json", summary)
    return summary


def _weekly_pairs(calendar: list[dt.date], start: dt.date, end: dt.date) -> list[dt.date]:
    from quantlab.universe.calendar import TradingCalendar

    cal = TradingCalendar(tuple(calendar))
    pairs = cal.rebalance_execution_dates(start=start, end=end, frequency="weekly")
    return [prev for _ex, prev in pairs if prev is not None]


def _period_returns_panel(panel: Any, r_prev: int, r_cur: int) -> np.ndarray:
    c0 = panel.adj_close[r_prev].astype(np.float64)
    c1 = panel.adj_close[r_cur].astype(np.float64)
    ok = np.isfinite(c0) & np.isfinite(c1) & (c0 > 0) & (c1 > 0)
    out = np.full(panel.n_syms, np.nan)
    out[ok] = c1[ok] / c0[ok] - 1.0
    return out


def _market_state_today(panel: Any, row: int) -> dict[str, float]:
    adj = panel.adj_close.astype(np.float64)
    lo = max(1, row - 24)
    rets = []
    for t in range(lo, row + 1):
        if t <= 0:
            continue
        prev = adj[t - 1]
        cur = adj[t]
        ok = np.isfinite(prev) & np.isfinite(cur) & (prev > 0) & (cur > 0)
        if ok.sum() >= 10:
            rets.append(float(np.mean(cur[ok] / prev[ok] - 1.0)))
    win = np.asarray(rets[-20:], dtype=np.float64)
    out = {"mkt_ret_20": float(np.sum(win)) if len(win) else 0.0, "mkt_vol_20": 0.0}
    if len(win) >= 2:
        out["mkt_vol_20"] = float(np.std(win, ddof=1) * np.sqrt(252.0))
    return out


def validate_shadow(store: Any) -> dict[str, Any]:
    root = shadow_root(store)
    pred_files = sorted((root / "predictions").glob("*/*.json"))
    if not pred_files:
        return {"n_predictions": 0, "n_validated": 0, "n_pending": 0, "note": "no predictions"}
    # latest warehouse bar
    max_bar = store.read_dataset("stock_bars").select(pl.col("date").max()).item()
    cal_frame = store.read_dataset("trade_calendar")
    calendar = sorted(d for d in cal_frame["trade_date"].to_list() if isinstance(d, dt.date))
    results = []
    n_val = n_pend = 0
    for pf in pred_files:
        p = json.loads(pf.read_text(encoding="utf-8"))
        cid = str(p.get("candidate_id"))
        sig = parse_date(str(p["signal_date"]))
        tgt = parse_date(str(p["target_date"]))
        vpath = root / "validations" / cid / f"{sig}.json"
        if vpath.exists():
            old = json.loads(vpath.read_text(encoding="utf-8"))
            results.append(old)
            if old.get("status") == "validated":
                n_val += 1
            else:
                n_pend += 1
            continue
        syms = list(p.get("symbols") or [])
        if max_bar is None or not isinstance(max_bar, dt.date) or max_bar < tgt:
            rec = {
                "schema": "quantlab.phase35.shadow_validation.v1",
                "candidate_id": cid,
                "signal_date": str(sig),
                "target_date": str(tgt),
                "status": "pending_no_target_bar",
                "latest_warehouse_bar": str(max_bar),
                "generated_at": p.get("generated_at"),
                "provenance_class": p.get("provenance_class"),
                "note": "target-date bar not yet available; no realized validation",
            }
            _write_json(vpath, rec)
            results.append(rec)
            n_pend += 1
            continue
        # target open -> next trading day open equal-weight (fallback last valid close)
        nxt = _next_trading_date(calendar, tgt)
        bars = store.read_dataset("stock_bars", symbols=syms, start=tgt, end=nxt) if syms else pl.DataFrame()
        rets = []
        if bars is not None and bars.height:
            by_sym = {str(k): v for k, v in bars.partition_by("symbol", as_dict=True).items()}
            for c0 in syms:
                g = by_sym.get(c0)
                if g is None or g.height == 0:
                    continue
                g = g.sort("date")
                r0 = g.filter(pl.col("date") == tgt)
                r1 = g.filter(pl.col("date") == nxt)
                if r0.height and r1.height:
                    o0 = r0["open"][0]
                    o1 = r1["open"][0]
                    if o0 and o1 and o0 > 0 and o1 > 0:
                        rets.append(float(o1 / o0 - 1.0))
        if not rets:
            rec = {
                "schema": "quantlab.phase35.shadow_validation.v1",
                "candidate_id": cid,
                "signal_date": str(sig),
                "target_date": str(tgt),
                "status": "pending_price_data",
                "latest_warehouse_bar": str(max_bar),
                "note": "target bar exists in calendar but missing/insufficient prices for selected symbols",
            }
            _write_json(vpath, rec)
            results.append(rec)
            n_pend += 1
        else:
            rec = {
                "schema": "quantlab.phase35.shadow_validation.v1",
                "candidate_id": cid,
                "signal_date": str(sig),
                "target_date": str(tgt),
                "status": "validated",
                "realized_equal_weight_open_to_next_open": float(np.mean(rets)),
                "n_priced": len(rets),
                "n_selected": len(syms),
                "provenance_class": p.get("provenance_class"),
                "validation_scope": "historical_replay_or_backfilled_not_prospective" if p.get("provenance_class") != "true_prospective" else "prospective",
            }
            _write_json(vpath, rec)
            results.append(rec)
            n_val += 1
    summary = {
        "schema": "quantlab.phase35.shadow_validation_summary.v1",
        "n_predictions": len(pred_files),
        "n_validated": n_val,
        "n_pending": n_pend,
        "latest_warehouse_bar": str(max_bar),
        "n_true_prospective": sum(1 for r in results if r.get("provenance_class") == "true_prospective" and r.get("status") == "validated"),
        "records": results,
    }
    _write_json(root / "validation_summary.json", summary)
    return summary


def shadow_status(store: Any) -> dict[str, Any]:
    root = shadow_root(store)
    pred_files = sorted((root / "predictions").glob("*/*.json"))
    by_candidate: dict[str, dict[str, Any]] = {}
    provenance_counts: dict[str, int] = {}
    true_prospective = 0
    for pf in pred_files:
        try:
            p = json.loads(pf.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        cid = str(p.get("candidate_id"))
        ent = by_candidate.setdefault(cid, {"n_predictions": 0, "latest_signal": None, "latest_target": None, "observation_only": p.get("observation_only"), "bias_audit_gate": (p.get("bias_audit_gate") or {}).get("status")})
        ent["n_predictions"] += 1
        sd = str(p.get("signal_date"))
        if ent["latest_signal"] is None or sd > ent["latest_signal"]:
            ent["latest_signal"] = sd
            ent["latest_target"] = p.get("target_date")
            ent["latest_generated_at"] = p.get("generated_at")
            ent["latest_provenance_class"] = p.get("provenance_class")
            ent["n_symbols"] = len(p.get("symbols") or [])
        prov = str(p.get("provenance_class") or "unknown")
        provenance_counts[prov] = provenance_counts.get(prov, 0) + 1
        if prov == "true_prospective":
            true_prospective += 1
    val_path = root / "validation_summary.json"
    val = json.loads(val_path.read_text(encoding="utf-8")) if val_path.exists() else {}
    manifest_path = root / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    max_bar = store.read_dataset("stock_bars").select(pl.col("date").max()).item()
    return {
        "schema": "quantlab.phase35.shadow_status.v1",
        "shadow_dir": str(root),
        "initialized": manifest_path.exists(),
        "manifest_candidates": [c["id"] for c in manifest.get("candidates", [])],
        "latest_warehouse_bar": str(max_bar),
        "n_predictions_total": len(pred_files),
        "n_candidates_with_predictions": len(by_candidate),
        "candidates": by_candidate,
        "provenance_class_counts": provenance_counts,
        "n_true_prospective": true_prospective,
        "validation": {k: val.get(k) for k in ("n_predictions", "n_validated", "n_pending", "n_true_prospective", "latest_warehouse_bar")} if val else {"status": "not_run"},
        "note": (
            "true_prospective = 0 until a genuine prediction is generated before target open on data after the latest warehouse bar. "
            "Historical replay/backfilled records are never counted as independent forward evidence."
        ),
    }


def shadow_compare(store: Any, signal_date: str | None = None) -> dict[str, Any]:
    root = shadow_root(store)
    pred_files = sorted((root / "predictions").glob("*/*.json"))
    if not pred_files:
        return {"n_predictions": 0, "note": "no predictions"}
    preds = [json.loads(p.read_text(encoding="utf-8")) for p in pred_files]
    dates = sorted({str(p["signal_date"]) for p in preds})
    sd = signal_date or dates[-1]
    latest = {p["candidate_id"]: p for p in preds if str(p["signal_date"]) == sd}
    # previous date per candidate
    by_cand: dict[str, list[dict]] = {}
    for p in preds:
        by_cand.setdefault(p["candidate_id"], []).append(p)
    rows = []
    sym_sets = {cid: set(p.get("symbols") or []) for cid, p in latest.items()}
    for cid, p in sorted(latest.items()):
        prev_dates = sorted(str(x["signal_date"]) for x in by_cand[cid] if str(x["signal_date"]) < sd)
        turnover = None
        prev_syms = None
        if prev_dates:
            prev = [x for x in by_cand[cid] if str(x["signal_date"]) == prev_dates[-1]][0]
            prev_syms = set(prev.get("symbols") or [])
            a, b = sym_sets[cid], prev_syms
            if a or b:
                turnover = 1.0 - len(a & b) / max(len(a | b), 1)
        # overlap with low_amount_30 / family_equal
        overlap = {}
        for other in sym_sets:
            if other == cid:
                continue
            u = sym_sets[cid] | sym_sets[other]
            overlap[other] = (len(sym_sets[cid] & sym_sets[other]) / len(u)) if u else None
        rows.append(
            {
                "candidate_id": cid,
                "signal_date": sd,
                "target_date": p.get("target_date"),
                "n_symbols": len(sym_sets[cid]),
                "observation_only": p.get("observation_only"),
                "formal_candidate": p.get("formal_candidate"),
                "bias_audit_gate": (p.get("bias_audit_gate") or {}).get("status"),
                "provenance_class": p.get("provenance_class"),
                "turnover_vs_previous_signal": turnover,
                "jaccard_overlap_vs_candidates": overlap,
                "top10_symbols": (p.get("symbols") or [])[:10],
                "weights_sum": float(sum((p.get("weights") or {}).values())),
            }
        )
    out = {
        "schema": "quantlab.phase35.shadow_compare.v1",
        "signal_date": sd,
        "n_predictions": len(latest),
        "rows": rows,
        "note": "Overlap/turnover diagnostics only; no realized forward performance for pending targets.",
    }
    _write_json(root / f"compare_{sd}.json", out)
    return out


def shadow_report(store: Any) -> dict[str, Any]:
    status = shadow_status(store)
    compare = shadow_compare(store)
    validate = validate_shadow(store) if status.get("n_predictions_total", 0) else {}
    root = shadow_root(store)
    lines = [
        "# Phase 3.5 Shadow Forward Validation Status",
        "",
        f"- Latest warehouse bar: `{status.get('latest_warehouse_bar')}`",
        f"- Predictions total: {status.get('n_predictions_total')}",
        f"- True prospective predictions: **{status.get('n_true_prospective')}**",
        f"- Provenance classes: `{status.get('provenance_class_counts')}`",
        f"- Validation: {validate.get('n_validated', 0)} validated / {validate.get('n_pending', 0)} pending",
        "- Mode: local simulation only; no broker, no orders, no installed timers.",
        "",
        "## Candidates (latest signal)",
        "",
        "| Candidate | n | obs-only | formal | audit gate | provenance | turnover vs prev | weights sum |",
        "|---|---:|---|---|---|---|---:|---:|",
    ]
    for r in compare.get("rows", []):
        lines.append(
            f"| {r['candidate_id']} | {r['n_symbols']} | {r['observation_only']} | {r['formal_candidate']} | "
            f"{r['bias_audit_gate']} | {r['provenance_class']} | {r['turnover_vs_previous_signal']} | {r['weights_sum']:.4f} |"
        )
    (root / "report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    _write_json(root / "report.json", {"status": status, "compare": compare, "validation": {k: validate.get(k) for k in ("n_predictions", "n_validated", "n_pending", "n_true_prospective")} if validate else {}})
    return {"status": status, "compare": compare, "validation_summary": {k: validate.get(k) for k in ("n_predictions", "n_validated", "n_pending", "n_true_prospective")} if validate else {}, "report_md": str(root / "report.md")}
