"""Phase 6.3 Hypothesis Generator: standardized falsifiable research protocol.

Lifecycle: DRAFT -> CRITICIZED -> REGISTERED -> QUEUED -> RUNNING ->
SUPPORTED / REJECTED / INCONCLUSIVE -> SUPERSEDED -> ARCHIVED.
Registered versions are immutable; every change creates a new row/version and
retains parent_hypothesis lineage.  Non-falsifiable/vague proposals are rejected
(no "find a higher-return strategy" hypotheses without metric/op/threshold).
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from quantlab.phase6 import common

SOURCES = (
    "PAPER_DERIVED",
    "FAILURE_DRIVEN",
    "CONTRADICTION_DRIVEN",
    "ECONOMIC_INTUITION",
    "FACTOR_COMBINATION",
    "CROSS_MARKET",
    "REGIME_DEPENDENCE",
    "AGENT_PROPOSED",
)
STATUSES = (
    "DRAFT",
    "CRITICIZED",
    "REGISTERED",
    "QUEUED",
    "RUNNING",
    "SUPPORTED",
    "REJECTED",
    "INCONCLUSIVE",
    "SUPERSEDED",
    "ARCHIVED",
)
TRANSITIONS: dict[str, set[str]] = {
    "DRAFT": {"DRAFT", "CRITICIZED", "REJECTED", "ARCHIVED"},
    "CRITICIZED": {"CRITICIZED", "REGISTERED", "REJECTED", "ARCHIVED"},
    "REGISTERED": {"REGISTERED", "QUEUED", "REJECTED", "ARCHIVED"},
    "QUEUED": {"QUEUED", "RUNNING", "REJECTED", "ARCHIVED"},
    "RUNNING": {"RUNNING", "SUPPORTED", "REJECTED", "INCONCLUSIVE", "ARCHIVED"},
    "SUPPORTED": {"SUPPORTED", "SUPERSEDED", "ARCHIVED"},
    "REJECTED": {"REJECTED", "SUPERSEDED", "ARCHIVED"},
    "INCONCLUSIVE": {"INCONCLUSIVE", "SUPERSEDED", "ARCHIVED"},
    "SUPERSEDED": {"SUPERSEDED", "ARCHIVED"},
    "ARCHIVED": {"ARCHIVED"},
}
DIRECTIONS = ("POSITIVE", "NEGATIVE", "TWO_SIDED", "NON_MONOTONIC", "NONE")

REQUIRED_FIELDS = (
    "title",
    "research_gap_ids",
    "question",
    "economic_rationale",
    "hypothesis",
    "null_hypothesis",
    "alternative_explanations",
    "expected_direction",
    "factor_definitions",
    "required_controls",
    "required_data",
    "predicted_behavior",
    "falsification_conditions",
    "primary_metric",
    "secondary_metrics",
    "acceptance_criteria",
    "rejection_criteria",
    "statistical_method",
    "multiple_testing_family",
    "experiment_budget",
    "compute_budget",
    "novelty",
    "similarity_to_existing",
    "dependencies",
    "status",
    "parent_hypothesis",
    "source",
)

VAGUE_PATTERNS = [
    r"^\s*(try to |尝试)?(find|寻找|找到).{0,20}(higher[- ]return|收益更高|更好).{0,10}(strategy|策略)?\s*[。.]?\s*$",
    r"^\s*(test|测试).{0,10}(whether|是否).{0,10}(strategy|策略).{0,10}(works|有效)\s*[。.]?\s*$",
]


class HypothesisError(ValueError):
    def __init__(self, message: str, *, code: str = "E_INVALID_HYPOTHESIS", errors: list[str] | None = None):
        super().__init__(message)
        self.code = code
        self.errors = errors or [message]


def _nonempty(x: Any) -> bool:
    if x is None:
        return False
    if isinstance(x, str):
        return bool(x.strip())
    if isinstance(x, (list, dict, tuple)):
        return len(x) > 0
    return True


def validate_hypothesis(h: dict[str, Any]) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    for f in REQUIRED_FIELDS:
        if f not in h:
            errors.append(f"missing field: {f}")
        elif f not in ("parent_hypothesis", "similarity_to_existing", "dependencies", "alternative_explanations") and not _nonempty(h.get(f)):
            errors.append(f"field {f} must be non-empty")
    if h.get("source") not in SOURCES:
        errors.append(f"source must be one of {SOURCES}")
    if h.get("status", "DRAFT") not in STATUSES:
        errors.append(f"status must be one of {STATUSES}")
    if h.get("expected_direction") not in DIRECTIONS:
        errors.append(f"expected_direction must be one of {DIRECTIONS}")
    for key in ("acceptance_criteria", "rejection_criteria"):
        crit = h.get(key)
        if not isinstance(crit, list) or not crit:
            errors.append(f"{key} must be a non-empty list")
            continue
        structured = [c for c in crit if isinstance(c, dict) and all(k in c for k in ("metric", "op", "value"))]
        textual_quant = [c for c in crit if isinstance(c, str) and re.search(r"(<=|>=|<|>|≤|≥)\s*-?\d", c)]
        if not structured and not textual_quant:
            errors.append(f"{key} must contain at least one structured {{metric, op, value}} criterion or quantitative comparator threshold")
        for c in crit:
            if isinstance(c, dict):
                if not c.get("metric") or not c.get("op") or "value" not in c:
                    errors.append(f"{key} structured criterion requires metric/op/value")
                if str(c.get("op")) not in ("<", "<=", ">", ">=", "==", "!="):
                    errors.append(f"{key} criterion op invalid: {c.get('op')}")
    # vague-hypothesis rejection
    for field in ("question", "hypothesis"):
        txt = str(h.get(field) or "").strip()
        for pat in VAGUE_PATTERNS:
            if re.match(pat, txt):
                errors.append(f"vague/non-falsifiable {field} rejected: {txt!r}")
    # primary metric must be referenced or explicit
    if not _nonempty(h.get("primary_metric")):
        errors.append("primary_metric required")
    if not isinstance(h.get("falsification_conditions"), list) or not h.get("falsification_conditions"):
        errors.append("falsification_conditions must be a non-empty list")
    if not isinstance(h.get("factor_definitions"), (list, dict)) or not h.get("factor_definitions"):
        errors.append("factor_definitions must be non-empty")
    if not isinstance(h.get("research_gap_ids"), list) or not h.get("research_gap_ids"):
        errors.append("research_gap_ids must be a non-empty list")
    if h.get("expected_direction") == "NONE":
        warnings.append("expected_direction NONE: confirm two-sided/non-monotonic test is pre-registered")
    # ---- Phase 7.16 P1 hypothesis direction / path / criterion checks ----
    dc = direction_consistency_checks(h)
    errors.extend(dc["errors"])
    warnings.extend(dc["warnings"])
    return {"valid": not errors, "errors": errors, "warnings": warnings}


_PATH_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*(\.[A-Za-z_][A-Za-z0-9_]*)*")
_DIR_SIGN = {
    "POSITIVE": 1, "higher_is_better": 1, "positive": 1, "asc": 1, "ascending": 1, "long_high": 1, "long_short": 1, "+": 1, "+1": 1, "1": 1,
    "NEGATIVE": -1, "lower_is_better": -1, "negative": -1, "desc": -1, "descending": -1, "long_low": -1, -1: -1, "-1": -1, "-": -1,
}


def _path_valid(text: str) -> bool:
    t = str(text or "").strip()
    if not t or ".." in t or t.lower() in {"tbd", "todo", "?", "..."}:
        return False
    allowed_suffix = {"across", "horizon", "horizons", "full", "period", "and", "or", "primary", "metric", "metrics", "ic", "rank_ic", "hac_t", "sharpe", "return"}
    for part in re.split(r"\s+(?:and|或|,|;)\s+|,|;", t):
        p = part.strip()
        if not p:
            continue
        toks = p.split()
        if not toks:
            continue
        if not _PATH_TOKEN.fullmatch(toks[0]):
            return False
        if ".." in toks[0] or toks[0].startswith(".") or toks[0].endswith("."):
            return False
        # reject free-form prose beyond a metric path: extra tokens only allowed as known descriptors
        for tok in toks[1:]:
            if tok.lower() not in allowed_suffix:
                return False
    return True


def _metric_class(metric: str) -> str | None:
    m = str(metric or "").lower()
    if "rank_ic" in m or "rankic" in m or m.endswith(".ic") or ".ic." in m or "ic_mean" in m:
        return "rank_ic"
    if "hac_t" in m or "hac-t" in m or ".t_stat" in m or "t_stat" in m:
        return "hac_t"
    if "sharpe" in m:
        return "sharpe"
    if "spread" in m or "top_minus_bottom" in m or "long_short" in m or "ls_return" in m:
        return "long_short"
    if "annual_return" in m or "annualized_return" in m or "cumulative_return" in m or "return" in m:
        return "return"
    return None


def direction_consistency_checks(h: dict[str, Any]) -> dict[str, Any]:
    """Validate expected direction vs primary metric path, factor orientation, RankIC/HAC-t/long-short sign and criteria types."""
    errors: list[str] = []
    warnings: list[str] = []
    direction = str(h.get("expected_direction") or "").upper()
    expected_sign = 1 if direction == "POSITIVE" else (-1 if direction == "NEGATIVE" else 0)
    # 1. primary metric path validation
    pm = h.get("primary_metric")
    if pm is not None and not _path_valid(str(pm)):
        errors.append(f"primary_metric path invalid: {pm!r} (must be one or more dotted metric paths, not placeholder/vague text)")
    # 2. factor orientation consistency
    fd_raw = h.get("factor_definitions")
    fd_items: list[Any] = []
    if isinstance(fd_raw, dict):
        for k, v in fd_raw.items():
            if isinstance(v, dict):
                fd_items.append({"name": k, **v})
            else:
                fd_items.append({"name": k})
    elif isinstance(fd_raw, list):
        fd_items = [x for x in fd_raw if isinstance(x, dict)]
    for fd in fd_items:
        if not isinstance(fd, dict):
            continue
        for key in ("direction", "orientation", "expected_sign", "sign", "expected_direction"):
            if key in fd and fd.get(key) is not None:
                ori = str(fd.get(key)).strip()
                ori_sign = _DIR_SIGN.get(ori) or _DIR_SIGN.get(ori.upper())
                if ori_sign is None:
                    vals = {str(v).lower() for v in _DIR_SIGN if isinstance(v, str)}
                    if ori.lower() in vals:
                        ori_sign = _DIR_SIGN[ori.lower()]
                if ori_sign is not None and expected_sign != 0 and ori_sign != expected_sign:
                    errors.append(
                        f"factor orientation conflict: factor {fd.get('name') or fd.get('expr')} declares {key}={ori!r} "
                        f"but expected_direction={direction}"
                    )
    # 3. criteria type validation + RankIC / HAC-t / long-short direction consistency
    for crit_key in ("acceptance_criteria", "rejection_criteria"):
        crit = h.get(crit_key)
        if not isinstance(crit, list):
            errors.append(f"{crit_key} must be a list")
            continue
        for i, c in enumerate(crit):
            if isinstance(c, str):
                if not c.strip():
                    errors.append(f"{crit_key}[{i}] must not be empty string")
                continue
            if not isinstance(c, dict):
                errors.append(f"{crit_key}[{i}] must be an object or string, got {type(c).__name__}")
                continue
            metric = c.get("metric")
            op = c.get("op")
            val = c.get("value")
            if not metric or not _path_valid(str(metric)):
                errors.append(f"{crit_key}[{i}] invalid metric path: {metric!r}")
            if op not in ("<", "<=", ">", ">=", "==", "!="):
                errors.append(f"{crit_key}[{i}] invalid op: {op!r}")
            if isinstance(val, bool) or not isinstance(val, (int, float)):
                errors.append(f"{crit_key}[{i}] value must be numeric for comparator criteria, got {type(val).__name__}: {val!r}")
                continue
            if crit_key != "acceptance_criteria" or expected_sign == 0:
                continue
            mclass = _metric_class(str(metric))
            if mclass is None:
                continue
            # Determine the sign the criterion demands of the metric value
            demands_positive = (op in (">", ">=") and float(val) >= 0) or (op in ("<", "<=") and float(val) < 0)
            demands_negative = (op in ("<", "<=") and float(val) <= 0) or (op in (">", ">=") and float(val) < 0)
            # special case op <= negative threshold demands negative; op >= positive demands positive
            if op in (">", ">=") and float(val) >= 0:
                demand = 1
            elif op in ("<", "<=") and float(val) <= 0:
                demand = -1
            elif op in ("<", "<=") and float(val) > 0:
                demand = 0  # e.g. Sharpe <= 0.5 is not a directional sign claim on expected sign
            elif op in (">", ">=") and float(val) < 0:
                demand = 0
            else:
                demand = 0
            if demand == 0:
                continue
            if mclass in ("rank_ic", "hac_t", "long_short", "sharpe", "return") and demand != expected_sign:
                label = {"rank_ic": "Rank IC sign", "hac_t": "HAC t-stat direction", "long_short": "long-short direction", "sharpe": "Sharpe direction", "return": "return direction"}[mclass]
                errors.append(
                    f"{crit_key}[{i}] {label} conflict: expected_direction={direction} but criterion "
                    f"{metric} {op} {val} demands {'positive' if demand > 0 else 'negative'} value"
                )
            if demands_positive and demands_negative:
                warnings.append(f"{crit_key}[{i}] criterion sign ambiguous")
    # 4. long-short direction in predicted_behavior vs expected_direction
    pb = str(h.get("predicted_behavior") or "").lower()
    if expected_sign != 0 and ("long-short" in pb or "long_short" in pb or "top minus bottom" in pb or "top-minus-bottom" in pb):
        if re.search(r"(long-short|long short).{0,20}(negative|loss|below zero|<\s*0)", pb) and expected_sign > 0:
            errors.append("predicted_behavior long-short direction conflict: mentions negative long-short return but expected_direction=POSITIVE")
        if re.search(r"(long-short|long short).{0,20}(positive|gain|above zero|>\s*0)", pb) and expected_sign < 0:
            errors.append("predicted_behavior long-short direction conflict: mentions positive long-short return but expected_direction=NEGATIVE")
    return {"errors": errors, "warnings": warnings, "expected_sign": expected_sign, "consistent": not errors}


def similarity(h1: dict[str, Any], h2: dict[str, Any]) -> dict[str, Any]:
    def toks(h: dict[str, Any], keys: tuple[str, ...]) -> set[str]:
        txt = " ".join(str(h.get(k) or "") for k in keys).lower()
        words = set(re.findall(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{1,2}", txt))
        return words

    t1, t2 = toks(h1, ("title", "question", "hypothesis", "economic_rationale")), toks(h2, ("title", "question", "hypothesis", "economic_rationale"))
    text_j = len(t1 & t2) / len(t1 | t2) if (t1 | t2) else 0.0

    def factors(h: dict[str, Any]) -> set[str]:
        fd = h.get("factor_definitions")
        out: set[str] = set()
        if isinstance(fd, dict):
            out.update(str(k).lower() for k in fd)
            for v in fd.values():
                if isinstance(v, dict) and v.get("expr"):
                    out.add(str(v["expr"]).lower())
        elif isinstance(fd, list):
            for v in fd:
                if isinstance(v, dict):
                    if v.get("name"):
                        out.add(str(v["name"]).lower())
                    if v.get("expr"):
                        out.add(str(v["expr"]).lower())
                else:
                    out.add(str(v).lower())
        return out

    f1, f2 = factors(h1), factors(h2)
    factor_j = len(f1 & f2) / len(f1 | f2) if (f1 | f2) else 0.0
    metric_eq = 1.0 if str(h1.get("primary_metric") or "") == str(h2.get("primary_metric") or "") and h1.get("primary_metric") else 0.0
    gap_j = 0.0
    g1 = set(h1.get("research_gap_ids") or [])
    g2 = set(h2.get("research_gap_ids") or [])
    if g1 | g2:
        gap_j = len(g1 & g2) / len(g1 | g2)
    score = round(0.5 * text_j + 0.25 * factor_j + 0.15 * gap_j + 0.10 * metric_eq, 4)
    reasons = []
    if score >= 0.6:
        reasons.append("high overall similarity")
    if factor_j >= 0.7:
        reasons.append("high factor overlap")
    if gap_j >= 0.7:
        reasons.append("same research gap(s)")
    return {"similarity": score, "text_jaccard": round(text_j, 4), "factor_jaccard": round(factor_j, 4), "gap_jaccard": round(gap_j, 4), "same_primary_metric": bool(metric_eq), "reasons": reasons, "threshold_duplicate": 0.72}


def _row(r: sqlite3.Row) -> dict[str, Any]:
    d = dict(r)
    payload = common.from_json(d.pop("payload_json")) or {}
    payload["hypothesis_id"] = d["hypothesis_id"]
    payload["version"] = d["version"]
    payload["content_hash"] = d["content_hash"]
    payload["status"] = d["status"]
    payload["source"] = d["source"]
    payload["parent_hypothesis"] = d.get("parent_hypothesis") or payload.get("parent_hypothesis")
    payload["created_at"] = d["recorded_at"]
    payload["updated_at"] = d["updated_at"]
    return payload


def propose_hypothesis(store: Any, payload: dict[str, Any], *, hypothesis_id: str | None = None, status: str = "DRAFT", allow_registered_id: bool = False) -> dict[str, Any]:
    h = dict(payload)
    for f in REQUIRED_FIELDS:
        if f not in h:
            h[f] = None
    # normalize minimal structure for drafts but keep validation errors visible
    h.setdefault("source", "AGENT_PROPOSED")
    h.setdefault("status", status)
    h.setdefault("alternative_explanations", [])
    h.setdefault("secondary_metrics", [])
    h.setdefault("dependencies", [])
    h.setdefault("similarity_to_existing", [])
    h.setdefault("parent_hypothesis", None)
    h.setdefault("novelty", "medium")
    h.setdefault("compute_budget", "bounded")
    h.setdefault("experiment_budget", {"max_experiments": 20})
    if status not in ("DRAFT", "CRITICIZED"):
        raise HypothesisError("propose status must be DRAFT or CRITICIZED", code="E_INVALID_HYPOTHESIS")
    if not isinstance(h.get("acceptance_criteria"), list):
        h["acceptance_criteria"] = [h["acceptance_criteria"]] if h.get("acceptance_criteria") else []
    if not isinstance(h.get("rejection_criteria"), list):
        h["rejection_criteria"] = [h["rejection_criteria"]] if h.get("rejection_criteria") else []
    if not isinstance(h.get("falsification_conditions"), list):
        h["falsification_conditions"] = [h["falsification_conditions"]] if h.get("falsification_conditions") else []
    if not isinstance(h.get("required_controls"), list):
        h["required_controls"] = [h["required_controls"]] if h.get("required_controls") else []
    if not isinstance(h.get("required_data"), list):
        h["required_data"] = [h["required_data"]] if h.get("required_data") else []
    if not isinstance(h.get("research_gap_ids"), list):
        h["research_gap_ids"] = [h["research_gap_ids"]] if h.get("research_gap_ids") else []
    if not isinstance(h.get("multiple_testing_family"), str):
        h["multiple_testing_family"] = str(h.get("multiple_testing_family") or "default")
    base = hypothesis_id or h.get("hypothesis_id")
    if not base:
        slug = re.sub(r"[^a-z0-9]+", "_", str(h.get("title") or "hypothesis").lower())[:40].strip("_") or "hypothesis"
        base = f"hyp_{slug}"
    h["hypothesis_id"] = base
    content_hash = common.canonical_hash({k: v for k, v in h.items() if k not in ("status", "created_at", "updated_at", "content_hash", "version", "hypothesis_id")})
    now_ts = common.now()
    with common.db(store) as con:
        latest = con.execute("SELECT * FROM hypotheses WHERE hypothesis_id=? ORDER BY version DESC LIMIT 1", (base,)).fetchone()
        if latest is not None:
            if latest["status"] != "DRAFT" and not allow_registered_id:
                raise HypothesisError(
                    f"hypothesis {base} v{latest['version']} is {latest['status']} and immutable; create a new hypothesis_id with parent_hypothesis={base!r}",
                    code="E_HYPOTHESIS_IMMUTABLE",
                )
            if latest["content_hash"] == content_hash:
                return _row(latest)
            version = int(latest["version"]) + 1
            h["parent_hypothesis"] = h.get("parent_hypothesis") or base
        else:
            version = 1
        h["version"] = version
        h["status"] = status
        con.execute(
            """INSERT INTO hypotheses (hypothesis_id, version, parent_hypothesis, title, payload_json, content_hash, status, source, recorded_at, updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (base, version, h.get("parent_hypothesis"), str(h.get("title") or ""), common.to_json(h), content_hash, status, str(h.get("source")), now_ts, now_ts),
        )
        con.execute(
            "INSERT INTO hypothesis_events (hypothesis_id, version, ts, event, detail_json) VALUES (?,?,?,?,?)",
            (base, version, now_ts, "proposed", common.to_json({"status": status, "content_hash": content_hash})),
        )
        row = con.execute("SELECT * FROM hypotheses WHERE hypothesis_id=? AND version=?", (base, version)).fetchone()
        return _row(row)


def get_hypothesis(store: Any, hypothesis_id: str, *, version: int | None = None) -> dict[str, Any] | None:
    with common.db(store) as con:
        if version is None:
            r = con.execute("SELECT * FROM hypotheses WHERE hypothesis_id=? ORDER BY version DESC LIMIT 1", (hypothesis_id,)).fetchone()
        else:
            r = con.execute("SELECT * FROM hypotheses WHERE hypothesis_id=? AND version=?", (hypothesis_id, int(version))).fetchone()
        return _row(r) if r is not None else None


def list_hypotheses(store: Any, *, status: str | None = None, source: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
    with common.db(store) as con:
        q = "SELECT * FROM hypotheses WHERE 1=1"
        params: list[Any] = []
        if status:
            q += " AND status=?"
            params.append(status)
        if source:
            q += " AND source=?"
            params.append(source)
        q += " ORDER BY hypothesis_id, version LIMIT ?"
        params.append(int(limit))
        return [_row(r) for r in con.execute(q, params).fetchall()]


def list_hypothesis_events(store: Any, hypothesis_id: str) -> list[dict[str, Any]]:
    with common.db(store) as con:
        rows = con.execute("SELECT * FROM hypothesis_events WHERE hypothesis_id=? ORDER BY id", (hypothesis_id,)).fetchall()
        return [{"event": r["event"], "version": r["version"], "ts": r["ts"], "detail": common.from_json(r["detail_json"])} for r in rows]


def duplicate_check(store: Any, h: dict[str, Any], *, threshold: float = 0.72) -> dict[str, Any]:
    hits = []
    for existing in list_hypotheses(store, limit=5000):
        if existing["hypothesis_id"] == h.get("hypothesis_id"):
            continue
        sim = similarity(h, existing)
        if sim["similarity"] >= threshold:
            hits.append({"hypothesis_id": existing["hypothesis_id"], "version": existing["version"], "status": existing["status"], "title": existing.get("title"), **sim})
    hits.sort(key=lambda x: -x["similarity"])
    return {"is_duplicate": bool(hits), "threshold": threshold, "matches": hits[:20]}


def validate_hypothesis_by_id(store: Any, hypothesis_id: str, *, version: int | None = None) -> dict[str, Any]:
    h = get_hypothesis(store, hypothesis_id, version=version)
    if h is None:
        raise HypothesisError(f"hypothesis not found: {hypothesis_id}", code="E_HYPOTHESIS_NOT_FOUND")
    val = validate_hypothesis(h)
    dup = duplicate_check(store, h)
    return {"hypothesis_id": hypothesis_id, "version": h["version"], **val, "duplicate_check": dup, "valid_extended": val["valid"] and not dup["is_duplicate"]}


def set_hypothesis_status(store: Any, hypothesis_id: str, status: str, *, reason: str = "", detail: dict[str, Any] | None = None, force: bool = False) -> dict[str, Any]:
    if status not in STATUSES:
        raise HypothesisError(f"unknown status {status}")
    now_ts = common.now()
    with common.db(store) as con:
        r = con.execute("SELECT * FROM hypotheses WHERE hypothesis_id=? ORDER BY version DESC LIMIT 1", (hypothesis_id,)).fetchone()
        if r is None:
            raise HypothesisError(f"hypothesis not found: {hypothesis_id}", code="E_HYPOTHESIS_NOT_FOUND")
        cur = r["status"]
        if not force and status not in TRANSITIONS.get(cur, set()):
            raise HypothesisError(f"invalid hypothesis transition {cur} -> {status}", code="E_INVALID_TRANSITION")
        con.execute("UPDATE hypotheses SET status=?, updated_at=? WHERE hypothesis_id=? AND version=?", (status, now_ts, hypothesis_id, int(r["version"])))
        con.execute(
            "INSERT INTO hypothesis_events (hypothesis_id, version, ts, event, detail_json) VALUES (?,?,?,?,?)",
            (hypothesis_id, int(r["version"]), now_ts, f"status:{cur}->{status}", common.to_json({"reason": reason, **(detail or {})})),
        )
    return get_hypothesis(store, hypothesis_id) or {}


def criticize_hypothesis(store: Any, hypothesis_id: str, *, reviewer: str = "critic", independent_context: bool = False, verdict: str = "PASS", notes: str = "") -> dict[str, Any]:
    return set_hypothesis_status(store, hypothesis_id, "CRITICIZED", reason=notes or f"pre-research critic verdict={verdict}", detail={"reviewer": reviewer, "verdict": verdict, "independent_context": independent_context})


def register_hypothesis(store: Any, hypothesis_id: str, *, allow_duplicate: bool = False, require_critic: bool = True) -> dict[str, Any]:
    h = get_hypothesis(store, hypothesis_id)
    if h is None:
        raise HypothesisError(f"hypothesis not found: {hypothesis_id}", code="E_HYPOTHESIS_NOT_FOUND")
    val = validate_hypothesis(h)
    if not val["valid"]:
        raise HypothesisError(f"hypothesis validation failed: {val['errors']}", code="E_INVALID_HYPOTHESIS", errors=val["errors"])
    if h["status"] not in ("DRAFT", "CRITICIZED"):
        raise HypothesisError(f"only DRAFT/CRITICIZED hypotheses can be registered (current {h['status']})", code="E_INVALID_TRANSITION")
    dup = duplicate_check(store, h)
    if dup["is_duplicate"] and not allow_duplicate:
        raise HypothesisError(
            f"duplicate hypothesis detected (max similarity {dup['matches'][0]['similarity']} with {dup['matches'][0]['hypothesis_id']}); pass allow_duplicate only if distinct",
            code="E_DUPLICATE_HYPOTHESIS",
        )
    with common.db(store) as con:
        if require_critic:
            rev = con.execute(
                "SELECT * FROM critic_reviews WHERE stage='pre' AND hypothesis_id=? ORDER BY created_at DESC LIMIT 1", (hypothesis_id,)
            ).fetchone()
            if rev is None:
                raise HypothesisError("pre-research critic review is required before registration (run critic pre)", code="E_CRITIC_REQUIRED")
            payload = common.from_json(rev["payload_json"]) or {}
            if rev["verdict"] == "FAIL" or payload.get("overall") == "FAIL":
                raise HypothesisError("pre-research critic verdict is FAIL; resolve issues before registration", code="E_CRITIC_FAILED")
    reason = "pre-registered" + (" (duplicate similarity disclosed)" if dup["is_duplicate"] else "")
    hout = set_hypothesis_status(store, hypothesis_id, "REGISTERED", reason=reason, detail={"duplicate_check": dup, "allow_duplicate": allow_duplicate})
    hout["duplicate_check"] = dup
    return hout


def reject_hypothesis(store: Any, hypothesis_id: str, *, reason: str, detail: dict[str, Any] | None = None) -> dict[str, Any]:
    if not str(reason).strip():
        raise HypothesisError("reject requires a non-empty reason", code="E_INVALID_HYPOTHESIS")
    return set_hypothesis_status(store, hypothesis_id, "REJECTED", reason=reason, detail=detail or {}, force=False)


def compare_hypotheses(store: Any, id_a: str, id_b: str) -> dict[str, Any]:
    a = get_hypothesis(store, id_a)
    b = get_hypothesis(store, id_b)
    if a is None or b is None:
        raise HypothesisError(f"hypothesis not found: {id_a if a is None else id_b}", code="E_HYPOTHESIS_NOT_FOUND")
    sim = similarity(a, b)
    field_diffs = {}
    for k in sorted(set(a) | set(b)):
        if k in ("created_at", "updated_at", "content_hash", "version", "hypothesis_id"):
            continue
        if common.to_json(a.get(k)) != common.to_json(b.get(k)):
            field_diffs[k] = {"a": a.get(k), "b": b.get(k)}
    return {"a": {"hypothesis_id": id_a, "version": a["version"], "status": a["status"], "title": a.get("title")}, "b": {"hypothesis_id": id_b, "version": b["version"], "status": b["status"], "title": b.get("title")}, "similarity": sim, "differing_fields": field_diffs}
