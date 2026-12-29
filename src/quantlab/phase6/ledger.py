"""Phase 6.7 Research Trial Ledger, budgets and statistical corrections.

All hypotheses, parameters, directions, runs, failures, rejections, parents,
family trial counts, observed intervals, pre-registrations and conclusion
changes are appended to SQLite.  Statistical methods declare assumptions and
return ``INSUFFICIENT_EVIDENCE`` when sample length / strategy matrix / trial
count requirements are not met.  Correlated experiments are not treated as
independent trials (effective trial count is computed and disclosed).
"""

from __future__ import annotations

import itertools
import math
from typing import Any

import numpy as np

from quantlab.phase6 import common

EVENT_KINDS = (
    "hypothesis_proposed",
    "hypothesis_rejected",
    "parameter_tried",
    "direction_tried",
    "run",
    "failure",
    "pre_registration",
    "conclusion_change",
    "observed_interval",
    "budget_blocked",
)


class BudgetExceeded(RuntimeError):
    def __init__(self, message: str, detail: dict[str, Any] | None = None):
        super().__init__(message)
        self.code = "E_BUDGET_EXCEEDED"
        self.detail = detail or {}


def record_event(
    store: Any,
    kind: str,
    *,
    hypothesis_id: str | None = None,
    research_id: str | None = None,
    family_id: str | None = None,
    parameter: str | None = None,
    value: Any = None,
    direction: str | None = None,
    status: str | None = None,
    observed_intervals: list[str] | None = None,
    evidence_refs: list[Any] | None = None,
    metadata: dict[str, Any] | None = None,
    event_key: str | None = None,
) -> dict[str, Any]:
    if kind not in EVENT_KINDS:
        raise ValueError(f"unknown trial event kind {kind}")
    ts = common.now()
    payload = {
        "kind": kind, "hypothesis_id": hypothesis_id, "research_id": research_id, "family_id": family_id,
        "parameter": parameter, "value": value, "direction": direction, "status": status,
        "observed_intervals": observed_intervals or [], "evidence_refs": evidence_refs or [], "metadata": metadata or {},
    }
    eid = "tr_" + common.canonical_hash({"key": event_key, **payload})[:16] if event_key else "tr_" + common.canonical_hash({**payload, "ts": ts})[:16]
    with common.db(store) as con:
        ex = con.execute("SELECT * FROM trial_events WHERE event_id=?", (eid,)).fetchone()
        if ex is not None:
            return dict(ex)
        con.execute(
            """INSERT INTO trial_events (event_id, ts, kind, hypothesis_id, research_id, family_id, parameter, value_json,
               direction, status, observed_intervals_json, evidence_refs_json, metadata_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                eid, ts, kind, hypothesis_id, research_id, family_id, parameter, common.to_json(value), direction, status,
                common.to_json(observed_intervals or []), common.to_json(evidence_refs or []), common.to_json(metadata or {}),
            ),
        )
        fam = family_id or hypothesis_id or research_id or "default"
        con.execute(
            "INSERT OR IGNORE INTO trial_families (family_id, description, updated_at) VALUES (?,?,?)",
            (fam, f"auto family {fam}", ts),
        )
        frow = con.execute("SELECT * FROM trial_families WHERE family_id=?", (fam,)).fetchone()
        intervals = set(common.from_json(frow["observed_intervals_json"]) or [])
        intervals.update(observed_intervals or [])
        pre = common.from_json(frow["pre_registrations_json"]) or []
        if kind == "pre_registration":
            pre.append({"hypothesis_id": hypothesis_id, "research_id": research_id, "ts": ts, "detail": metadata or {}})
        con.execute(
            """UPDATE trial_families SET trial_count=?, hypothesis_count=?, observed_intervals_json=?,
               pre_registrations_json=?, updated_at=? WHERE family_id=?""",
            (
                int(frow["trial_count"]) + (1 if kind in ("parameter_tried", "direction_tried", "run") else 0),
                int(frow["hypothesis_count"]) + (1 if kind == "hypothesis_proposed" else 0),
                common.to_json(sorted(intervals)), common.to_json(pre), ts, fam,
            ),
        )
        return dict(con.execute("SELECT * FROM trial_events WHERE event_id=?", (eid,)).fetchone())


def record_pre_registration(store: Any, *, hypothesis_id: str, research_id: str | None = None, family_id: str | None = None, spec_hash: str | None = None, acceptance: Any = None, observed_intervals: list[str] | None = None, evidence_refs: list[Any] | None = None) -> dict[str, Any]:
    return record_event(
        store, "pre_registration", hypothesis_id=hypothesis_id, research_id=research_id, family_id=family_id,
        status="pre_registered", observed_intervals=observed_intervals or ["2016-01-01..2025-12-31 (viewed history; exploratory)"],
        evidence_refs=evidence_refs or [], metadata={"spec_hash": spec_hash, "acceptance": acceptance},
        event_key=f"prereg:{hypothesis_id}:{research_id}:{spec_hash}",
    )


def record_run(store: Any, *, research_id: str, hypothesis_id: str | None = None, family_id: str | None = None, status: str = "completed", parameters: dict[str, Any] | None = None, observed_intervals: list[str] | None = None, evidence_refs: list[Any] | None = None, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    return record_event(
        store, "run", hypothesis_id=hypothesis_id, research_id=research_id, family_id=family_id, status=status,
        observed_intervals=observed_intervals or [], evidence_refs=evidence_refs or [],
        metadata={"parameters": parameters or {}, **(metadata or {})},
    )


def record_failure(store: Any, *, research_id: str, reason: str, hypothesis_id: str | None = None, family_id: str | None = None, evidence_refs: list[Any] | None = None) -> dict[str, Any]:
    return record_event(store, "failure", hypothesis_id=hypothesis_id, research_id=research_id, family_id=family_id, status="failed", metadata={"reason": reason}, evidence_refs=evidence_refs or [])


def record_conclusion_change(store: Any, *, hypothesis_id: str, old_conclusion: str, new_conclusion: str, reason: str, research_id: str | None = None, family_id: str | None = None) -> dict[str, Any]:
    return record_event(store, "conclusion_change", hypothesis_id=hypothesis_id, research_id=research_id, family_id=family_id, metadata={"old": old_conclusion, "new": new_conclusion, "reason": reason})


def list_events(store: Any, *, kind: str | None = None, family_id: str | None = None, hypothesis_id: str | None = None, research_id: str | None = None, limit: int = 2000) -> list[dict[str, Any]]:
    with common.db(store) as con:
        q = "SELECT * FROM trial_events WHERE 1=1"
        params: list[Any] = []
        for col, val in (("kind", kind), ("family_id", family_id), ("hypothesis_id", hypothesis_id), ("research_id", research_id)):
            if val:
                q += f" AND {col}=?"
                params.append(val)
        q += " ORDER BY ts, event_id LIMIT ?"
        params.append(int(limit))
        rows = con.execute(q, params).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["value"] = common.from_json(d.pop("value_json"))
        d["observed_intervals"] = common.from_json(d.pop("observed_intervals_json"))
        d["evidence_refs"] = common.from_json(d.pop("evidence_refs_json"))
        d["metadata"] = common.from_json(d.pop("metadata_json"))
        out.append(d)
    return out


def families(store: Any) -> list[dict[str, Any]]:
    with common.db(store) as con:
        rows = con.execute("SELECT * FROM trial_families ORDER BY family_id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["observed_intervals"] = common.from_json(d.pop("observed_intervals_json"))
        d["pre_registrations"] = common.from_json(d.pop("pre_registrations_json"))
        out.append(d)
    return out


def family_trial_counts(store: Any) -> dict[str, int]:
    with common.db(store) as con:
        rows = con.execute("SELECT family_id, COUNT(*) c FROM trial_events WHERE kind IN ('parameter_tried','direction_tried','run') GROUP BY family_id").fetchall()
        return {str(r["family_id"]): int(r["c"]) for r in rows}


def summary(store: Any) -> dict[str, Any]:
    ev = list_events(store, limit=100000)
    by_kind: dict[str, int] = {}
    for e in ev:
        by_kind[e["kind"]] = by_kind.get(e["kind"], 0) + 1
    intervals = sorted({i for e in ev for i in (e.get("observed_intervals") or [])})
    return {
        "schema": "quantlab.trial_ledger.v1",
        "n_events": len(ev),
        "by_kind": by_kind,
        "families": families(store),
        "family_trial_counts": family_trial_counts(store),
        "observed_intervals": intervals,
        "budgets": budget_status(store),
    }


# ---------------------------------------------------------------- budgets
def set_budget(
    store: Any,
    scope: str,
    scope_id: str,
    *,
    max_hypotheses: int | None = None,
    max_experiments: int | None = None,
    max_configs: int | None = None,
    approved_by: str | None = None,
    note: str = "",
    expand_only_with_approval: bool = True,
) -> dict[str, Any]:
    now = common.now()
    with common.db(store) as con:
        ex = con.execute("SELECT * FROM budgets WHERE scope=? AND scope_id=?", (scope, scope_id)).fetchone()
        if ex is not None and expand_only_with_approval:
            if max_hypotheses is not None and ex["max_hypotheses"] is not None and max_hypotheses > int(ex["max_hypotheses"]) and not approved_by:
                raise BudgetExceeded("budget expansion requires approved_by (manual approval)", {"scope": scope, "scope_id": scope_id})
            if max_experiments is not None and ex["max_experiments"] is not None and max_experiments > int(ex["max_experiments"]) and not approved_by:
                raise BudgetExceeded("budget expansion requires approved_by (manual approval)", {"scope": scope, "scope_id": scope_id})
            if max_configs is not None and ex["max_configs"] is not None and max_configs > int(ex["max_configs"]) and not approved_by:
                raise BudgetExceeded("budget expansion requires approved_by (manual approval)", {"scope": scope, "scope_id": scope_id})
        con.execute(
            """INSERT INTO budgets (scope, scope_id, max_hypotheses, max_experiments, max_configs, used_hypotheses, used_experiments, used_configs, approved_by, approved_at, note, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)
               ON CONFLICT(scope, scope_id) DO UPDATE SET max_hypotheses=excluded.max_hypotheses, max_experiments=excluded.max_experiments,
                 max_configs=excluded.max_configs, approved_by=COALESCE(excluded.approved_by, budgets.approved_by),
                 approved_at=COALESCE(excluded.approved_at, budgets.approved_at), note=excluded.note, updated_at=excluded.updated_at""",
            (
                scope, scope_id, max_hypotheses, max_experiments, max_configs,
                int(ex["used_hypotheses"]) if ex is not None else 0,
                int(ex["used_experiments"]) if ex is not None else 0,
                int(ex["used_configs"]) if ex is not None else 0,
                approved_by, now if approved_by else (ex["approved_at"] if ex is not None else None), note, now,
            ),
        )
        return dict(con.execute("SELECT * FROM budgets WHERE scope=? AND scope_id=?", (scope, scope_id)).fetchone())


def consume_budget(store: Any, scope: str, scope_id: str, *, hypotheses: int = 0, experiments: int = 0, configs: int = 0) -> dict[str, Any]:
    now = common.now()
    with common.db(store) as con:
        ex = con.execute("SELECT * FROM budgets WHERE scope=? AND scope_id=?", (scope, scope_id)).fetchone()
        if ex is None:
            return {"scope": scope, "scope_id": scope_id, "budget_defined": False, "consumed": {"hypotheses": hypotheses, "experiments": experiments, "configs": configs}}
        usage = {
            "hypotheses": (int(ex["used_hypotheses"]), int(ex["max_hypotheses"]) if ex["max_hypotheses"] is not None else None),
            "experiments": (int(ex["used_experiments"]), int(ex["max_experiments"]) if ex["max_experiments"] is not None else None),
            "configs": (int(ex["used_configs"]), int(ex["max_configs"]) if ex["max_configs"] is not None else None),
        }
        inc = {"hypotheses": hypotheses, "experiments": experiments, "configs": configs}
        for k, (used, limit) in usage.items():
            if limit is not None and used + inc[k] > limit:
                raise BudgetExceeded(f"budget exceeded for {scope}:{scope_id} {k} {used}+{inc[k]} > {limit}", {"scope": scope, "scope_id": scope_id, "resource": k, "used": used, "requested": inc[k], "limit": limit})
        con.execute(
            "UPDATE budgets SET used_hypotheses=used_hypotheses+?, used_experiments=used_experiments+?, used_configs=used_configs+?, updated_at=? WHERE scope=? AND scope_id=?",
            (hypotheses, experiments, configs, now, scope, scope_id),
        )
        return dict(con.execute("SELECT * FROM budgets WHERE scope=? AND scope_id=?", (scope, scope_id)).fetchone())


def budget_status(store: Any) -> list[dict[str, Any]]:
    with common.db(store) as con:
        rows = con.execute("SELECT * FROM budgets ORDER BY scope, scope_id").fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["utilization"] = {
            "hypotheses": (d["used_hypotheses"] / d["max_hypotheses"]) if d["max_hypotheses"] else None,
            "experiments": (d["used_experiments"] / d["max_experiments"]) if d["max_experiments"] else None,
            "configs": (d["used_configs"] / d["max_configs"]) if d["max_configs"] else None,
        }
        out.append(d)
    return out


# ------------------------------------------------------- statistical methods
INSUFFICIENT = "INSUFFICIENT_EVIDENCE"


def _clean_series(x: Any) -> np.ndarray:
    arr = np.asarray(x, dtype=np.float64).ravel()
    return arr[np.isfinite(arr)]


def newey_west_hac(series: Any, *, lag: int = 4, min_n: int = 20) -> dict[str, Any]:
    x = _clean_series(series)
    n = len(x)
    if n < min_n:
        return {"status": INSUFFICIENT, "reason": f"n={n} < min_n={min_n}", "method": "Newey-West HAC", "n": n}
    mu = float(x.mean())
    u = x - mu
    gamma0 = float(np.dot(u, u) / n)
    var = gamma0
    max_lag = min(int(lag), n - 1)
    for k in range(1, max_lag + 1):
        w = 1.0 - k / (max_lag + 1.0)
        var += 2.0 * w * float(np.dot(u[k:], u[:-k]) / n)
    se = math.sqrt(max(var, 0.0) / n)
    t = mu / se if se > 0 else None
    return {"status": "OK", "method": "Newey-West HAC", "n": n, "lag": int(lag), "mean": mu, "se": se, "t": t, "assumptions": {"stationarity": "assumed", "lag_selection": "exogenous" if lag else "zero"}}


def bootstrap_mean(series: Any, *, n_boot: int = 1000, block: int = 1, seed: int = 0, min_n: int = 20) -> dict[str, Any]:
    x = _clean_series(series)
    n = len(x)
    if n < min_n:
        return {"status": INSUFFICIENT, "reason": f"n={n} < min_n={min_n}", "method": "block_bootstrap" if block > 1 else "bootstrap", "n": n}
    rng = np.random.default_rng(int(seed))
    block = max(1, int(block))
    means = np.empty(int(n_boot))
    if block == 1:
        for i in range(n_boot):
            means[i] = float(rng.choice(x, size=n, replace=True).mean())
    else:
        starts = np.arange(max(1, n - block + 1))
        n_blocks = int(math.ceil(n / block))
        for i in range(n_boot):
            idx = rng.choice(starts, size=n_blocks, replace=True)
            sample = np.concatenate([x[j:j + block] for j in idx])[:n]
            means[i] = float(sample.mean())
    lo, hi = np.quantile(means, [0.025, 0.975])
    obs = float(x.mean())
    p = 2.0 * min(float((means <= 0).mean()), float((means >= 0).mean()))
    return {"status": "OK", "method": "block_bootstrap" if block > 1 else "iid_bootstrap", "n": n, "n_boot": int(n_boot), "block": block, "seed": int(seed), "mean": obs, "se": float(np.std(means, ddof=1)), "ci95": [float(lo), float(hi)], "p_two_sided": min(1.0, float(p))}


def permutation_test(series: Any, *, n_perm: int = 1000, seed: int = 0, min_n: int = 20) -> dict[str, Any]:
    x = _clean_series(series)
    n = len(x)
    if n < min_n:
        return {"status": INSUFFICIENT, "reason": f"n={n} < min_n={min_n}", "method": "permutation", "n": n}
    rng = np.random.default_rng(int(seed))
    obs = abs(float(x.mean()))
    cnt = 0
    for _ in range(int(n_perm)):
        s = rng.permutation(x)
        if abs(float(s.mean())) >= obs:
            cnt += 1
    return {"status": "OK", "method": "permutation_sign_flip_series", "n": n, "n_perm": int(n_perm), "observed_abs_mean": obs, "p_value": (cnt + 1) / (n_perm + 1), "seed": int(seed)}


def bh_fdr(pvals: list[float | None], *, alpha: float = 0.05) -> dict[str, Any]:
    idx = [(i, float(p)) for i, p in enumerate(pvals) if p is not None and math.isfinite(float(p))]
    m = len(idx)
    q: list[float | None] = [None] * len(pvals)
    if not idx:
        return {"method": "Benjamini-Hochberg", "n_tests": 0, "q_values": q, "n_significant": 0, "alpha": alpha, "status": INSUFFICIENT}
    order = sorted(idx, key=lambda t: t[1])
    prev = 1.0
    for rank in range(m, 0, -1):
        i, p = order[rank - 1]
        val = min(prev, p * m / rank)
        q[i] = float(min(1.0, max(val, 0.0)))
        prev = q[i]
    return {"method": "Benjamini-Hochberg", "n_tests": m, "q_values": q, "n_significant": int(sum(1 for x in q if x is not None and x <= alpha)), "alpha": alpha, "status": "OK", "assumptions": {"independence_or_prds": "assumed (BH valid under PRDS); correlated trials reduce effective independence"}}
    # note: p-values are approximate and correlated trials should be disclosed


def holm(pvals: list[float | None], *, alpha: float = 0.05) -> dict[str, Any]:
    idx = [(i, float(p)) for i, p in enumerate(pvals) if p is not None and math.isfinite(float(p))]
    m = len(idx)
    adj: list[float | None] = [None] * len(pvals)
    if not idx:
        return {"method": "Holm", "n_tests": 0, "adjusted_p": adj, "n_significant": 0, "alpha": alpha, "status": INSUFFICIENT}
    order = sorted(idx, key=lambda t: t[1])
    running = 0.0
    for j, (i, p) in enumerate(order):
        val = max(running, min(1.0, (m - j) * p))
        running = val
        adj[i] = val
    return {"method": "Holm", "n_tests": m, "adjusted_p": adj, "n_significant": int(sum(1 for x in adj if x is not None and x <= alpha)), "alpha": alpha, "status": "OK", "assumptions": {"family_wise_error": "strong control without independence"}}


def effective_trials(returns_matrix: Any, *, min_corr: float | None = None) -> dict[str, Any]:
    """Effective number of independent trials from the correlation structure.

    Correlated trials are NOT independent; N_eff = N / (1 + (N-1) * mean|rho|).
    """
    arr = np.asarray(returns_matrix, dtype=np.float64)
    if arr.ndim != 2:
        return {"status": INSUFFICIENT, "reason": "returns_matrix must be 2D (T x N)", "n_trials": None}
    T, N = arr.shape
    if N < 2 or T < 30:
        return {"status": INSUFFICIENT, "reason": f"T={T}, N={N} below minimum (T>=30, N>=2)", "n_trials": N}
    ok = np.all(np.isfinite(arr), axis=0) & (np.nanstd(arr, axis=0) > 0)
    arr = arr[:, ok]
    N2 = arr.shape[1]
    if N2 < 2:
        return {"status": INSUFFICIENT, "reason": "fewer than 2 finite non-constant strategy columns", "n_trials": N2}
    corr = np.corrcoef(arr, rowvar=False)
    iu = np.triu_indices_from(corr, k=1)
    rho = np.abs(corr[iu])
    mean_abs_rho = float(np.nanmean(rho))
    n_eff = float(N2 / (1.0 + (N2 - 1) * mean_abs_rho)) if N2 > 1 else 1.0
    return {
        "status": "OK", "method": "effective_trials_correlation", "T": int(T), "n_trials": int(N2),
        "mean_abs_pairwise_corr": mean_abs_rho, "effective_trials": n_eff,
        "correlated_trials_note": "correlated trials are not independent; use effective_trials for DSR/多重检验 disclosure",
    }


def deflated_sharpe_ratio(returns: Any, *, n_trials: int, trial_returns_matrix: Any | None = None, min_obs: int = 60) -> dict[str, Any]:
    """Deflated Sharpe Ratio (Bailey & Lopez de Prado) with assumption checks."""
    x = _clean_series(returns)
    T = len(x)
    if min_obs > T:
        return {"status": INSUFFICIENT, "reason": f"T={T} < min_obs={min_obs}", "method": "DSR"}
    if n_trials is None or int(n_trials) < 2:
        return {"status": INSUFFICIENT, "reason": "n_trials must be >= 2 to deflate for multiple testing", "method": "DSR"}
    sd = float(np.std(x, ddof=1))
    if sd <= 0:
        return {"status": INSUFFICIENT, "reason": "zero return variance", "method": "DSR"}
    sr = float(np.mean(x) / sd)
    # skewness / kurtosis of returns
    m2 = float(np.mean((x - x.mean()) ** 2))
    m3 = float(np.mean((x - x.mean()) ** 3))
    m4 = float(np.mean((x - x.mean()) ** 4))
    skew = m3 / (m2 ** 1.5) if m2 > 0 else 0.0
    kurt = m4 / (m2 ** 2) if m2 > 0 else 3.0
    n_eff = float(int(n_trials))
    eff_info = None
    if trial_returns_matrix is not None:
        eff = effective_trials(trial_returns_matrix)
        eff_info = eff
        if eff.get("status") == "OK":
            n_eff = max(2.0, float(eff["effective_trials"]))
    from statistics import NormalDist

    nd = NormalDist()
    var_sr = (1.0 + 0.5 * sr * sr - skew * sr + (kurt - 3.0) / 4.0 * sr * sr) / max(T - 1, 1)
    var_sr = max(var_sr, 1e-12)
    gamma = 0.5772156649
    sr0 = math.sqrt(var_sr) * ((1.0 - gamma) * nd.inv_cdf(1.0 - 1.0 / n_eff) + gamma * nd.inv_cdf(1.0 - 1.0 / (n_eff * math.e)))
    denom = math.sqrt(max(1.0 - skew * sr + (kurt - 1.0) / 4.0 * sr * sr, 1e-12))
    dsr = nd.cdf((sr - sr0) * math.sqrt(T - 1) / denom)
    return {
        "status": "OK", "method": "Deflated Sharpe Ratio", "T": T, "n_trials": int(n_trials),
        "effective_trials": n_eff, "raw_sharpe_per_period": sr, "skew": skew, "kurtosis": kurt,
        "expected_max_sharpe_null": float(sr0), "dsr_probability": float(dsr),
        "significant_at_5pct": bool(dsr >= 0.95),
        "assumptions": {"iid_returns": "approximately assumed", "non_normal_tail_adjusted": True, "effective_trials": eff_info or "not supplied (n_trials used directly; correlated trials may overstate independence)"},
    }


def pbo(returns_matrix: Any, *, n_blocks: int = 8, max_combinations: int = 500) -> dict[str, Any]:
    """Probability of Backtest Overfitting via CSCV-style block splits."""
    arr = np.asarray(returns_matrix, dtype=np.float64)
    if arr.ndim != 2:
        return {"status": INSUFFICIENT, "reason": "strategy matrix must be 2D (T x N)", "method": "PBO"}
    T, N = arr.shape
    if T < 60 or N < 2:
        return {"status": INSUFFICIENT, "reason": f"T={T}, N={N} below requirements (T>=60, N>=2)", "method": "PBO"}
    if n_blocks % 2 != 0:
        n_blocks -= 1
    if n_blocks < 4 or n_blocks > T:
        return {"status": INSUFFICIENT, "reason": f"invalid n_blocks={n_blocks} (need even >=4)", "method": "PBO"}
    # drop constant/NaN columns
    ok = np.all(np.isfinite(arr), axis=0) & (np.std(arr, axis=0) > 0)
    arr = arr[:, ok]
    N = arr.shape[1]
    if N < 2:
        return {"status": INSUFFICIENT, "reason": "fewer than 2 finite non-constant strategies", "method": "PBO"}
    blocks = np.array_split(arr, n_blocks, axis=0)
    combos = list(itertools.combinations(range(n_blocks), n_blocks // 2))
    if len(combos) > max_combinations:
        rng = np.random.default_rng(0)
        pick = rng.choice(len(combos), size=max_combinations, replace=False)
        combos = [combos[int(i)] for i in sorted(pick)]
    logits = []
    n_overfit = 0
    for comb in combos:
        is_idx = set(comb)
        is_data = np.vstack([blocks[i] for i in comb])
        oos_data = np.vstack([blocks[i] for i in range(n_blocks) if i not in is_idx])
        is_sr = np.array([np.mean(is_data[:, j]) / np.std(is_data[:, j], ddof=1) if np.std(is_data[:, j], ddof=1) > 0 else -1e9 for j in range(N)])
        oos_sr = np.array([np.mean(oos_data[:, j]) / np.std(oos_data[:, j], ddof=1) if np.std(oos_data[:, j], ddof=1) > 0 else -1e9 for j in range(N)])
        best = int(np.argmax(is_sr))
        rank = float(np.mean(oos_sr <= oos_sr[best]))
        rank = min(max(rank, 1e-6), 1 - 1e-6)
        logit = math.log(rank / (1.0 - rank))
        logits.append(logit)
        if rank <= 0.5:
            n_overfit += 1
    prob = n_overfit / len(combos)
    return {
        "status": "OK", "method": "PBO_CSCV_block_splits", "T": int(T), "n_strategies": int(N),
        "n_blocks": int(n_blocks), "n_splits": len(combos), "pbo": float(prob),
        "median_logit_oos_rank": float(np.median(logits)),
        "assumptions": {"strategy_matrix_required": True, "stationarity": "assumed", "combinatorial_splits": len(combos)},
    }


def extreme_event_diagnostic(returns: Any, *, top_k: int = 5) -> dict[str, Any]:
    """Ex-post diagnostic: dependence of mean/Sharpe on a few extreme days/stocks.

    Not a tradable strategy result: removal is ex-post only.
    """
    x = _clean_series(returns)
    n = len(x)
    if n < 10:
        return {"status": INSUFFICIENT, "reason": f"n={n} < 10", "method": "extreme_event_diagnostic"}
    s = np.sort(x)
    total = float(np.sum(x))
    top_positive = s[-top_k:]
    top_negative = s[:top_k]
    mean_all = float(np.mean(x))
    mean_ex_best = float(np.mean(x[~np.isin(x, top_positive, assume_unique=False)])) if n > top_k else None
    mean_ex_worst = float(np.mean(x[~np.isin(x, top_negative, assume_unique=False)])) if n > top_k else None
    pos_sum = float(np.sum(top_positive)) if top_positive.size else 0.0
    neg_sum = float(np.sum(top_negative)) if top_negative.size else 0.0
    share_best = pos_sum / total if total > 0 else None
    share_worst = neg_sum / total if total < 0 else None
    sensitive = False
    if mean_ex_best is not None and mean_all > 0 and mean_ex_best <= 0.25 * mean_all:
        sensitive = True
    if mean_ex_worst is not None and mean_all < 0 and mean_ex_worst >= 0.25 * mean_all:
        sensitive = True
    return {
        "status": "OK",
        "method": "extreme_event_diagnostic",
        "n": n,
        "mean_all": mean_all,
        "median": float(np.median(x)),
        "best_k_sum": pos_sum,
        "worst_k_sum": neg_sum,
        "share_of_total_from_best_k": share_best,
        "share_of_total_from_worst_k": share_worst,
        "mean_excluding_best_k": mean_ex_best,
        "mean_excluding_worst_k": mean_ex_worst,
        "extreme_event_sensitive": bool(sensitive),
        "note": "ex-post diagnostic only; removal of extreme days/stocks is not a tradable strategy",
    }
