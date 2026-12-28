"""Research memory: SQLite structured records + FTS5 + Chinese substring search,
evidence classes, relations, duplicate detection and idempotent historical import.

No vector DB, no embeddings.  Every imported fact references the original
artifact/document; agent speculation is never stored as verified fact (each
record carries an evidence class: Observation / Hypothesis / Evidence /
Conclusion / Limitation).
"""

from __future__ import annotations

import contextlib
import json
from pathlib import Path
from typing import Any

from quantlab.agent.envelope import ErrorCode
from quantlab.agent.store import connect, now_utc
from quantlab.errors import QuantlabError

EVIDENCE_CLASSES = ("Observation", "Hypothesis", "Evidence", "Conclusion", "Limitation")
RELATIONS = ("SUPPORTS", "CONTRADICTS", "EXTENDS", "DUPLICATES", "SUPERSEDES", "DEPENDS_ON")
JSON_FIELDS = (
    "factors_json", "strategy_params_json", "results_json", "risk_metrics_json",
    "linked_experiments_json", "evidence_sources_json", "overturned_conclusions_json",
    "attempted_parameter_ranges_json", "artifact_refs_json",
)


class MemoryError(QuantlabError):
    def __init__(self, message: str, *, code: str = ErrorCode.MEMORY_NOT_FOUND):
        super().__init__(message)
        self.code = code


def _to_json(v: Any) -> str | None:
    if v is None:
        return None
    if isinstance(v, str):
        return v
    return json.dumps(v, ensure_ascii=False, sort_keys=True, default=str)


def _from_json(v: Any) -> Any:
    if v is None:
        return None
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:  # noqa: BLE001
            return v
    return v


def _decode(item: dict[str, Any]) -> dict[str, Any]:
    out = dict(item)
    for f in JSON_FIELDS:
        key = f.replace("_json", "")
        if f in out:
            out[key] = _from_json(out.pop(f))
    return out


def _index_fts(conn: Any, memory_id: int, title: str, item: dict[str, Any]) -> None:
    body_parts = [
        title,
        str(item.get("question") or ""),
        str(item.get("hypothesis") or ""),
        str(item.get("economic_rationale") or ""),
        str(item.get("conclusion") or ""),
        str(item.get("failure_reasons") or ""),
        str(item.get("data_biases") or ""),
        str(item.get("known_defects") or ""),
        str(item.get("suitable_regimes") or ""),
        str(item.get("unsuitable_regimes") or ""),
        str(item.get("future_suggestions") or ""),
        json.dumps(item.get("factors"), ensure_ascii=False, default=str) if item.get("factors") is not None else "",
        json.dumps(item.get("results"), ensure_ascii=False, default=str) if item.get("results") is not None else "",
    ]
    body = "\n".join(p for p in body_parts if p)
    conn.execute("DELETE FROM memory_fts WHERE memory_id=?", (memory_id,))
    conn.execute("DELETE FROM memory_fts5 WHERE memory_id=?", (memory_id,))
    conn.execute("INSERT INTO memory_fts (memory_id, title, body) VALUES (?,?,?)", (memory_id, title, body))
    with contextlib.suppress(Exception):
        conn.execute("INSERT INTO memory_fts5 (memory_id, title, body) VALUES (?,?,?)", (memory_id, title, body))


def add_memory_item(store: Any, item: dict[str, Any], *, overwrite: bool = False) -> dict[str, Any]:
    title = str(item.get("title") or "").strip()
    if not title:
        raise MemoryError("memory item requires title", code=ErrorCode.INVALID_SPEC)
    kind = str(item.get("kind") or item.get("evidence_class") or "Evidence")
    if kind not in EVIDENCE_CLASSES:
        raise MemoryError(f"kind must be one of {EVIDENCE_CLASSES}", code=ErrorCode.INVALID_SPEC)
    source_key = item.get("source_key")
    now = now_utc()
    conn = connect(store)
    try:
        fields = (
            "source_key", "kind", "title", "question", "hypothesis", "economic_rationale",
            "data_used", "factors_json", "strategy_params_json", "results_json",
            "risk_metrics_json", "failure_reasons", "data_biases", "known_defects",
            "suitable_regimes", "unsuitable_regimes", "conclusion", "future_suggestions",
            "linked_experiments_json", "evidence_sources_json", "confidence", "overturned_by",
            "overturned_conclusions_json", "attempted_parameter_ranges_json", "artifact_refs_json",
            "stage", "created_at", "updated_at",
        )
        vals = {
            "source_key": source_key,
            "kind": kind,
            "title": title,
            "question": item.get("question"),
            "hypothesis": item.get("hypothesis"),
            "economic_rationale": item.get("economic_rationale"),
            "data_used": item.get("data_used"),
            "factors_json": _to_json(item.get("factors")),
            "strategy_params_json": _to_json(item.get("strategy_params")),
            "results_json": _to_json(item.get("results")),
            "risk_metrics_json": _to_json(item.get("risk_metrics")),
            "failure_reasons": item.get("failure_reasons"),
            "data_biases": item.get("data_biases"),
            "known_defects": item.get("known_defects"),
            "suitable_regimes": item.get("suitable_regimes"),
            "unsuitable_regimes": item.get("unsuitable_regimes"),
            "conclusion": item.get("conclusion"),
            "future_suggestions": item.get("future_suggestions"),
            "linked_experiments_json": _to_json(item.get("linked_experiments")),
            "evidence_sources_json": _to_json(item.get("evidence_sources")),
            "confidence": item.get("confidence"),
            "overturned_by": item.get("overturned_by"),
            "overturned_conclusions_json": _to_json(item.get("overturned_conclusions")),
            "attempted_parameter_ranges_json": _to_json(item.get("attempted_parameter_ranges")),
            "artifact_refs_json": _to_json(item.get("artifact_refs")),
            "stage": item.get("stage") or "EXPLORATORY",
            "created_at": now,
            "updated_at": now,
        }
        existing = None
        if source_key:
            existing = conn.execute("SELECT * FROM memory_items WHERE source_key=?", (source_key,)).fetchone()
        if existing is not None:
            if not overwrite:
                row = dict(existing)
                return {"memory_id": int(row["id"]), "created": False, "updated": False, "source_key": source_key}
            vals["updated_at"] = now
            vals["created_at"] = existing["created_at"]
            sets = ", ".join(f"{f}=?" for f in fields if f != "source_key")
            params = [vals[f] for f in fields if f != "source_key"] + [int(existing["id"])]
            conn.execute(f"UPDATE memory_items SET {sets} WHERE id=?", params)
            mid = int(existing["id"])
            _index_fts(conn, mid, title, item)
            conn.commit()
            return {"memory_id": mid, "created": False, "updated": True, "source_key": source_key}
        cols = ", ".join(fields)
        qs = ", ".join("?" for _ in fields)
        cur = conn.execute(f"INSERT INTO memory_items ({cols}) VALUES ({qs})", [vals[f] for f in fields])
        mid = int(cur.lastrowid)
        _index_fts(conn, mid, title, item)
        conn.commit()
        return {"memory_id": mid, "created": True, "updated": False, "source_key": source_key}
    finally:
        conn.close()


def _item_by_id(conn: Any, item_id: int) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM memory_items WHERE id=?", (item_id,)).fetchone()
    if row is None:
        return None
    d = _decode(dict(row))
    rels = conn.execute(
        """SELECT r.relation, r.note, r.dst_id, m.title AS dst_title, m.kind AS dst_kind
           FROM memory_relations r JOIN memory_items m ON m.id=r.dst_id WHERE r.src_id=?""",
        (item_id,),
    ).fetchall()
    incoming = conn.execute(
        """SELECT r.relation, r.note, r.src_id, m.title AS src_title, m.kind AS src_kind
           FROM memory_relations r JOIN memory_items m ON m.id=r.src_id WHERE r.dst_id=?""",
        (item_id,),
    ).fetchall()
    d["relations_out"] = [dict(r) for r in rels]
    d["relations_in"] = [dict(r) for r in incoming]
    return d


def get_memory_item(store: Any, item_id: int) -> dict[str, Any]:
    conn = connect(store)
    try:
        d = _item_by_id(conn, int(item_id))
        if d is None:
            raise MemoryError(f"memory item not found: {item_id}")
        return d
    finally:
        conn.close()


def list_memory(store: Any, *, kind: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    conn = connect(store)
    try:
        if kind:
            rows = conn.execute(
                "SELECT * FROM memory_items WHERE kind=? ORDER BY id LIMIT ?", (kind, limit)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM memory_items ORDER BY id LIMIT ?", (limit,)).fetchall()
        return [_decode(dict(r)) for r in rows]
    finally:
        conn.close()


def _query_tokens(query: str) -> list[str]:
    q = query.strip()
    if not q:
        return []
    toks = [t for t in q.replace(",", " ").replace("，", " ").split() if t]
    # add CJK bigrams/trigrams as searchable fragments
    cjk = [ch for ch in q if "\u4e00" <= ch <= "\u9fff"]
    if len(cjk) >= 2:
        for i in range(len(cjk) - 1):
            toks.append(cjk[i] + cjk[i + 1])
    return list(dict.fromkeys(toks))


def search_memory(
    store: Any,
    query: str,
    *,
    limit: int = 10,
    kind: str | None = None,
    include_relations: bool = False,
) -> dict[str, Any]:
    """Hybrid FTS5 + substring search (works for Chinese without tokenizer)."""
    q = (query or "").strip()
    if not q:
        return {"query": q, "n_results": 0, "results": []}
    conn = connect(store)
    try:
        scores: dict[int, float] = {}
        # FTS5 (ASCII/word tokens)
        try:
            fts = conn.execute(
                "SELECT memory_id, bm25(memory_fts5) AS rank FROM memory_fts5 WHERE memory_fts5 MATCH ? LIMIT 100",
                (q.replace('"', " "),),
            ).fetchall()
            for r in fts:
                scores[int(r["memory_id"])] = scores.get(int(r["memory_id"]), 0.0) + 5.0
        except Exception:  # noqa: BLE001
            pass
        tokens = _query_tokens(q)
        rows = conn.execute("SELECT * FROM memory_items").fetchall()
        qlow = q.lower()
        allowed_ids: set[int] = set()
        for row in rows:
            if kind and row["kind"] != kind:
                continue
            allowed_ids.add(int(row["id"]))
            d = _decode(dict(row))
            hay_parts = [
                str(d.get("title") or ""), str(d.get("question") or ""), str(d.get("hypothesis") or ""),
                str(d.get("economic_rationale") or ""), str(d.get("conclusion") or ""),
                str(d.get("failure_reasons") or ""), str(d.get("data_biases") or ""),
                str(d.get("known_defects") or ""), str(d.get("suitable_regimes") or ""),
                str(d.get("unsuitable_regimes") or ""), str(d.get("future_suggestions") or ""),
                json.dumps(d.get("factors"), ensure_ascii=False, default=""),
                json.dumps(d.get("results"), ensure_ascii=False, default=""),
            ]
            hay = "\n".join(hay_parts).lower()
            score = scores.get(int(d["id"]), 0.0)
            hit_sub = qlow in hay
            t_hits = sum(1 for t in tokens if t.lower() in hay)
            if hit_sub:
                score += 10.0
            score += 2.0 * t_hits
            if score > 0:
                scores[int(d["id"])] = score
        scores = {mid: sc for mid, sc in scores.items() if mid in allowed_ids}
        ranked = sorted(scores.items(), key=lambda kv: (-kv[1], kv[0]))[:limit]
        results = []
        for mid, sc in ranked:
            d = _item_by_id(conn, mid)
            if d is None:
                continue
            item = {
                "memory_id": mid,
                "score": round(sc, 3),
                "kind": d["kind"],
                "title": d["title"],
                "question": d.get("question"),
                "hypothesis": d.get("hypothesis"),
                "economic_rationale": d.get("economic_rationale"),
                "conclusion": d.get("conclusion"),
                "failure_reasons": d.get("failure_reasons"),
                "data_biases": d.get("data_biases"),
                "known_defects": d.get("known_defects"),
                "suitable_regimes": d.get("suitable_regimes"),
                "unsuitable_regimes": d.get("unsuitable_regimes"),
                "future_suggestions": d.get("future_suggestions"),
                "results": d.get("results"),
                "factors": d.get("factors"),
                "confidence": d.get("confidence"),
                "stage": d.get("stage"),
                "evidence_sources": d.get("evidence_sources"),
                "artifact_refs": d.get("artifact_refs"),
                "linked_experiments": d.get("linked_experiments"),
                "attempted_parameter_ranges": d.get("attempted_parameter_ranges"),
                "overturned_by": d.get("overturned_by"),
                "overturned_conclusions": d.get("overturned_conclusions"),
            }
            if include_relations:
                item["relations_out"] = d.get("relations_out")
                item["relations_in"] = d.get("relations_in")
            results.append(item)
        return {"query": q, "n_results": len(results), "results": results}
    finally:
        conn.close()


def add_relation(store: Any, src_id: int, dst_id: int, relation: str, note: str | None = None) -> dict[str, Any]:
    rel = relation.upper()
    if rel not in RELATIONS:
        raise MemoryError(f"relation must be one of {RELATIONS}", code=ErrorCode.INVALID_SPEC)
    conn = connect(store)
    try:
        for rid in (src_id, dst_id):
            if conn.execute("SELECT 1 FROM memory_items WHERE id=?", (int(rid),)).fetchone() is None:
                raise MemoryError(f"memory item not found: {rid}")
        conn.execute(
            "INSERT OR IGNORE INTO memory_relations (src_id, dst_id, relation, note, created_at) VALUES (?,?,?,?,?)",
            (int(src_id), int(dst_id), rel, note, now_utc()),
        )
        conn.commit()
        row = conn.execute(
            "SELECT * FROM memory_relations WHERE src_id=? AND dst_id=? AND relation=?",
            (int(src_id), int(dst_id), rel),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def find_item_by_source_key(store: Any, source_key: str) -> dict[str, Any] | None:
    conn = connect(store)
    try:
        row = conn.execute("SELECT id FROM memory_items WHERE source_key=?", (source_key,)).fetchone()
        if row is None:
            return None
        return _item_by_id(conn, int(row["id"]))
    finally:
        conn.close()


def detect_duplicates(
    store: Any,
    *,
    question: str | None = None,
    factors: list[str] | None = None,
    keywords: list[str] | None = None,
    limit: int = 8,
) -> dict[str, Any]:
    """Find prior research with overlapping question/factors; surfaces failure history."""
    parts: list[str] = []
    if question:
        parts.append(question)
    if factors:
        parts.extend(factors)
    if keywords:
        parts.extend(keywords)
    query = " ".join(p for p in parts if p).strip()
    if not query:
        return {"query": "", "duplicate_risk": "unknown", "matches": []}
    res = search_memory(store, query, limit=limit, include_relations=True)
    matches = []
    for r in res["results"]:
        prior_failure = any(
            str(r.get(k) or "")
            for k in ("failure_reasons", "data_biases", "known_defects", "overturned_by")
        )
        matches.append(
            {
                "memory_id": r["memory_id"],
                "title": r["title"],
                "kind": r["kind"],
                "score": r["score"],
                "conclusion": r.get("conclusion"),
                "failure_reasons": r.get("failure_reasons"),
                "data_biases": r.get("data_biases"),
                "known_defects": r.get("known_defects"),
                "suitable_regimes": r.get("suitable_regimes"),
                "unsuitable_regimes": r.get("unsuitable_regimes"),
                "confidence": r.get("confidence"),
                "prior_failure_or_bias": prior_failure,
                "artifact_refs": r.get("artifact_refs"),
            }
        )
    risk = "low"
    if matches:
        top = matches[0]["score"]
        if top >= 12 or sum(m["prior_failure_or_bias"] for m in matches) >= 1 and top >= 6:
            risk = "high"
        elif top >= 6:
            risk = "medium"
    return {
        "query": query,
        "duplicate_risk": risk,
        "matches": matches,
        "advice": (
            "High duplicate risk: review prior failures, conditions and incremental value before running a new study; "
            "record at least one new falsifiable hypothesis/test that differs from prior work."
            if risk == "high"
            else "Check related memory before registering a new plan."
        ),
    }


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        pass
    return None


def _m(run: dict[str, Any] | None) -> dict[str, Any]:
    if not run:
        return {}
    m = run.get("metrics") if isinstance(run.get("metrics"), dict) else run
    keys = ("cumulative_return", "annualized_return", "annualized_volatility", "sharpe", "max_drawdown", "total_costs", "turnover_annualized")
    return {k: m.get(k) for k in keys if k in m}


def import_historical_memory(store: Any, *, artifacts_dir: Path | str | None = None, overwrite: bool = False) -> dict[str, Any]:
    """Idempotently import key Phase 2–3.5 experiments into research memory.

    Numbers are read from real artifacts when present; otherwise the exact
    documented values (with document reference) are used.  Original experiment
    references are preserved in ``linked_experiments`` / ``artifact_refs``.
    """
    art = Path(artifacts_dir) if artifacts_dir else Path(store.settings.artifacts_dir)
    p35 = art / "experiments" / "phase3_5"
    matrix = p35 / "matrix" / "runs"

    def load_run(name: str) -> dict[str, Any] | None:
        return _read_json(matrix / f"{name}.json")

    reval = _read_json(p35 / "revalidation" / "revalidation.json") or {}
    b1_pre = (reval.get("strategies") or {}).get("min_float_cap") or {}
    b3 = load_run("B3_low_amount")
    a5 = load_run("A5_random_selection")
    load_run("A6_style_matched_random")
    c3 = load_run("C3_family_equal_weight")
    c5 = load_run("C5_historical_icir_weight")
    d2 = load_run("D2_ridge")
    d5 = load_run("D5_lightgbm")
    e1 = load_run("E1_equal_weight")
    e4 = load_run("E4_minimum_variance")
    e8 = load_run("E8_transaction_cost_aware")
    b1 = load_run("B1_min_float_cap_remediated")
    reb = _read_json(p35 / "robustness" / "robustness.json") or {}
    rev_metrics = _read_json(art / "backtests" / "p3_rev20_baseline" / "metrics.json") or {}
    p2_rev = _read_json(art / "backtests" / "pf_rev20_10y" / "metrics.json") or {}
    shadow_pre = _read_json(art / "research" / "phase3_5" / "shadow" / "validation_summary.json") or {}
    _read_json(art / "experiments" / "phase3_5" / "model_registry_overview.json") or {}

    items: list[dict[str, Any]] = []

    # 1. reversal_20 failure
    rev_metrics = rev_metrics or rev_metrics
    items.append({
        "source_key": "phase2_3:reversal_20_failure",
        "kind": "Conclusion",
        "title": "20日反转因子 Top30 组合严重亏损（reversal_20 failure）",
        "question": "为什么 reversal_20 IC 为正但 Top30 组合亏损约 98%？",
        "hypothesis": "reversal_20 在中段截面单调，但极端右尾（最跌破股票）反转失效且集中于困境/退市/停牌股票。",
        "economic_rationale": "短期反转在非极端样本有效；极端下跌尾部反映困境风险、退市与流动性折价，而非可交易反转溢价。",
        "data_used": "dv_2718f96460ed / earlier dv_aa0f5ec7e4e8; A股 2016-2025; stock_bars, adj_factors, stock_dividends, delistings, st_status",
        "factors": ["reversal_20", "momentum_20"],
        "strategy_params": {"strategy": "single_factor_top", "top_n": 30, "rebalance": "weekly", "initial_capital": 1_000_000},
        "results": {
            "phase2_pf_rev20_10y": _m(p2_rev) or {"cumulative_return": -0.9789, "annualized_return": -0.3299, "sharpe": -1.512, "max_drawdown": -0.98},
            "phase3_baseline": _m(rev_metrics) or {"cumulative_return": -0.9789},
            "phase35_reversal_20_2016_2025": {"cumulative_return": -0.8714, "annualized_return": -0.1916, "sharpe": -0.6232, "max_drawdown": -0.9041},
            "rank_ic_daily_5d": 0.056186,
            "zero_cost_cumulative_return": -0.9263,
        },
        "failure_reasons": "极端尾部反转（inverted-U/tail failure）；困境、ST、停牌、退市股集中；valid_observations 窗口下长期停牌复盘产生极端分数；高换手成本与最小佣金；整手/现金约束。",
        "data_biases": "极端尾部未来退市/停牌比例高；complete-case 前向收益丢弃退市/停牌股；历史 ST 仅覆盖深市。",
        "known_defects": "极值尾部包含大量不可交易/退市股；不做退市幸存者调整会高估或低估极端组表现。",
        "suitable_regimes": "中段截面（排除最极端右尾），短持有期反转在正常流动性股票中相对有效。",
        "unsuitable_regimes": "极端下跌尾部、ST/退市/长期停牌复牌、高换手成本环境。",
        "conclusion": "正 IC 与 Top30 亏损不矛盾：IC 捕捉广泛中段关系，Top30 持有极端右尾；亏损源于尾部失效、困境组成、窗口伪影、换手成本与手数/现金约束，不是引擎错误。",
        "future_suggestions": "若重做 20d reversal，应先排除极端尾部（rank band 11-110 / 过滤 ST/近期缺口/退市），并作为新假设记录；亏损历史必须保留。",
        "linked_experiments": ["pf_rev20_10y", "p3_rev20_baseline", "res_reversal_20_baseline", "p31_rev20_frozen_valid_observations"],
        "evidence_sources": ["docs/REVERSAL_20_RESEARCH.md", "docs/PHASE2_RESULTS.md", "docs/PHASE3_5_RESULTS.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/backtests/p3_rev20_baseline/metrics.json", "artifacts/backtests/pf_rev20_10y/metrics.json", "artifacts/research/res_reversal_20_baseline"],
        "stage": "EXPLORATORY",
        "attempted_parameter_ranges": {"top_n": [10, 30, 50, 100, 300, 500, 1000], "rebalance": ["daily", "weekly", "monthly"]},
    })

    # 2. momentum failure
    items.append({
        "source_key": "phase3_5:momentum_20_failure",
        "kind": "Conclusion",
        "title": "20日动量因子 Top30 组合失败（momentum_20 failure）",
        "question": "momentum_20 在 A 股 Top30 组合表现如何？",
        "hypothesis": "A 股短期动量在极端多头尾部同样出现尾部反转/拥挤，高换手成本进一步拖累。",
        "economic_rationale": "A 股散户结构下短期动量常表现为反转；20日动量与反转近似镜像。",
        "data_used": "dv_2718f96460ed; 2016-2025 A股",
        "factors": ["momentum_20"],
        "strategy_params": {"strategy": "single_factor_top", "top_n": 30, "rebalance": "weekly"},
        "results": {"cumulative_return": -0.9865, "annualized_return": -0.3602, "sharpe": -2.2061, "max_drawdown": -0.9867, "rank_ic_5d": -0.0516},
        "failure_reasons": "极端动量尾部反转、换手成本、困境/停牌股；20日动量与 reversal_20 近似镜像（RankIC 符号相反）。",
        "data_biases": "与 reversal_20 同源尾部/ST/退市偏差。",
        "known_defects": "Top30 结果不代表多空或宽组合。",
        "suitable_regimes": "未观察到稳定适用 regime（全期负收益）。",
        "unsuitable_regimes": "A股 2016-2025 短期追高。",
        "conclusion": "momentum_20 的 2016-2025 Top30 回测为 -98.65%，是失败历史记录，不能被删除或忽略。",
        "future_suggestions": "若要研究动量，需改用中期/行业中性化并预注册新假设。",
        "linked_experiments": ["phase3_5_revalidation_strategies", "p33_exp0_A"],
        "evidence_sources": ["docs/PHASE3_5_RESULTS.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/experiments/phase3_5/revalidation/revalidation.json"],
        "stage": "EXPLORATORY",
    })

    # 3. random selection loss
    items.append({
        "source_key": "phase3_1_3_5:random_selection_loss",
        "kind": "Evidence",
        "title": "随机选股 Top30 基准长期亏损（random selection loss）",
        "question": "随机等权选 30 只股票的基准表现如何？",
        "hypothesis": "A 股小市值/流动性 universe 中随机 Top30 受小盘股整体与交易成本拖累。",
        "economic_rationale": "作为选择策略对照，随机选择刻画无技能选股的分布中心。",
        "data_used": "dv_2718f96460ed; 2016-2025; seed 0",
        "factors": [],
        "strategy_params": {"strategy": "random_selection", "top_n": 30, "random_seed": 0, "rebalance": "weekly"},
        "results": _m(a5) or {"cumulative_return": -0.6816, "annualized_return": -0.1119, "sharpe": -0.3963, "max_drawdown": -0.8077},
        "failure_reasons": "随机 30 组合本身高换手/高成本、小盘暴露、退市结算损失；不是策略，只是基准。",
        "data_biases": "与所有组合相同的数据偏差；退市结算。",
        "known_defects": "单一 seed 仅作展示；Phase 3.1 200 seeds 分布另见 RANDOM_SELECTION_RESEARCH.md。",
        "suitable_regimes": "作为对照基准，不追求收益。",
        "unsuitable_regimes": "不应被引用为可投资策略。",
        "conclusion": "随机 Top30 2016-2025 累计 -68.16% / Sharpe -0.396（seed 0）；说明无技能随机选择在该高换手成本与股票池下同样大幅亏损。",
        "future_suggestions": "比较任何单因子时，应同时报告随机 Top30 与风格匹配随机。",
        "linked_experiments": ["A5_random_selection", "p31_random_seed0_trading_days"],
        "evidence_sources": ["docs/PHASE3_5_RESULTS.md", "docs/RANDOM_SELECTION_RESEARCH.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/experiments/phase3_5/matrix/runs/A5_random_selection.json"],
        "stage": "EXPLORATORY",
    })

    # 4. low-amount performance
    items.append({
        "source_key": "phase3_5:low_amount_performance",
        "kind": "Evidence",
        "title": "低成交额策略 2016-2025 表现（low-amount 318.73%）",
        "question": "A股低成交额策略 2016-2025 是否具有独立 Alpha？",
        "hypothesis": "低成交额可能反映流动性风险溢价或小市值暴露，需中性化/基准对照验证。",
        "economic_rationale": "低流动性资产可能要求溢价；但也可能只是小盘/微盘风格代理。",
        "data_used": "dv_2718f96460ed + overlay; 2016-2025; A股",
        "factors": ["amount_mean_20"],
        "strategy_params": {"strategy": "low_liquidity", "factor": "amount_mean_20", "top_n": 30, "rebalance": "weekly", "initial_capital": 1_000_000},
        "results": _m(b3) or {"cumulative_return": 3.1873, "annualized_return": 0.1601, "sharpe": 0.7984, "max_drawdown": -0.4610, "total_costs": 451561.56, "turnover_annualized": 20.35},
        "failure_reasons": "尚未在注册的 001 号研究中拆分小市值/行业暴露、成本/容量/结构性约束；318.73% 是历史探索结果，不等于独立 Alpha。",
        "data_biases": "退市结算损失（1,932 行）已计入；历史 ST 仅深市；流通股本缺失/估算。",
        "known_defects": "2016-2025 历史已被查看，只能作为 EXPLORATORY；Top30 低成交额容量有限。",
        "suitable_regimes": "待 001 研究验证。",
        "unsuitable_regimes": "大资金容量约束、流动性枯竭期。",
        "conclusion": "低成交额 Top30 2016-2025 累计 +318.73% / 年化 16.01% / Sharpe 0.798 / MDD -46.10%，但独立 Alpha 来源尚需注册研究 001 分解验证。",
        "future_suggestions": "按研究 001 计划：总/流通市值中性化、行业中性化、风格控制、匹配随机、成本/容量敏感性。",
        "linked_experiments": ["B3_low_amount", "p32_exp1_A_low_liquidity", "p33_exp0_A"],
        "evidence_sources": ["docs/PHASE3_5_RESULTS.md", "docs/LOW_LIQUIDITY_RESEARCH.md", "docs/PHASE3_2_RESULTS.md"],
        "confidence": "medium",
        "artifact_refs": ["artifacts/experiments/phase3_5/matrix/runs/B3_low_amount.json"],
        "stage": "EXPLORATORY",
    })

    # 5. min float cap pre-remediation survivorship bias
    items.append({
        "source_key": "phase3_3_3_5:min_float_cap_survivorship_bias",
        "kind": "Conclusion",
        "title": "最小流通市值策略 756.57% 的幸存者偏差（float shares survivorship bias）",
        "question": "最小流通市值策略 756.57% 是否可信？",
        "hypothesis": "2016 后退市 SH/SZ 股票缺流通股本导致无法入选/持有，高估收益。",
        "economic_rationale": "退市股票流通股本缺失造成策略只看存活股票，形成幸存者偏差。",
        "data_used": "dv_2718f96460ed; float_shares_daily, share_capital, delistings; overlay rem_phase35_v1",
        "factors": ["float_market_cap"],
        "strategy_params": {"strategy": "single_factor_bottom", "factor": "float_market_cap", "top_n": 30},
        "results": {
            "pre_remediation": {"cumulative_return": b1_pre.get("cumulative_pre", 7.5657), "annualized_return": b1_pre.get("annualized_pre", 0.2495), "sharpe": b1_pre.get("sharpe_pre", 0.8984), "max_drawdown": b1_pre.get("max_drawdown_pre", -0.4834)},
            "post_remediation": _m(b1) or {"cumulative_return": 1.1593, "annualized_return": 0.0831, "sharpe": 0.4230, "max_drawdown": -0.4840},
            "p0_missing_float_shares_symbols": 253,
            "delisting_settlement_pnl": b1_pre.get("delisting_settlement_pnl_post", -1854397.0),
        },
        "failure_reasons": "253 个 2016+ 退市 SH/SZ 股票缺少流通股本 → float_market_cap 缺失 → 策略无法持有退市股（幸存者偏差）；修复后收益从 756.57% 降至 115.93%。",
        "data_biases": "幸存者偏差（流通股本缺失）；估算股本为非官方（Tencent 成交额/换手率推导，overlay only）。",
        "known_defects": "rem_phase35_v1 overlay 全部为 estimated，不是官方数据；历史限价/公告日/开盘量缺失。",
        "suitable_regimes": "作为数据偏差诊断基准，不作为正式 Alpha。",
        "unsuitable_regimes": "不宜作为可投资策略或正式 Alpha 结论。",
        "conclusion": "756.57% 不可信：是退市股票流通股本缺失导致的幸存者偏差；用估算流通股本修复后为 115.93%（仍为探索性、非官方数据）。",
        "future_suggestions": "任何小市值/低流动性结论都必须使用修复后的股本或明确披露幸存者偏差。",
        "linked_experiments": ["p33_exp0_C", "p33_exp1_B_common_universe", "p33_exp1_C_common_universe", "B1_min_float_cap_pre_remediation", "B1_min_float_cap_remediated"],
        "evidence_sources": ["docs/FLOAT_SHARES_DATA_AUDIT.md", "docs/SURVIVORSHIP_BIAS_REMEDIATION.md", "docs/PHASE3_3_RESULTS.md", "docs/PHASE3_5_RESULTS.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/experiments/phase3_3/exp0_reproduction.json", "artifacts/experiments/phase3_5/revalidation/revalidation.json", "artifacts/experiments/phase3_5/matrix/runs/B1_min_float_cap_remediated.json"],
        "stage": "EXPLORATORY",
    })

    # 6. delisted share remediation
    items.append({
        "source_key": "phase3_5:delisted_share_remediation",
        "kind": "Evidence",
        "title": "退市股票流通股本修复（253/253 估算覆盖，仅 overlay）",
        "question": "如何修复 2016+ 退市股票流通股本缺失？",
        "hypothesis": "用腾讯日线成交额/换手率推导流通股本可覆盖退市股票，但只能标记 estimated 且仅 overlay。",
        "economic_rationale": "修复数据覆盖以消除幸存者偏差，同时明确估算质量层级。",
        "data_used": "Tencent stock_zh_a_hist_tx (volume/turnover); artifacts/research/phase3_5/remediation/float_shares_remediated.parquet; dv_2718f96460ed 未修改",
        "factors": ["float_market_cap", "float_ratio", "market_cap"],
        "strategy_params": {"overlay_id": "rem_phase35_v1", "estimator": "raw_causal forward-fill, never future backfill"},
        "results": {"covered_delisted_symbols": "253/253", "quality": "all estimated, never official", "masking_validation_top30_overlap_mean": 0.9868670234664473, "masking_validation_median_mape_rank_corr": 0.9995165218009563},
        "failure_reasons": "估算值非官方；无法验证公告口径；overlay 不写回原始 warehouse。",
        "data_biases": "估算误差在尾部 P99 约 12%；股本变动日误差。",
        "known_defects": "仅修复退市 SH/SZ 流通股本；历史限价、公告日、开盘量等缺口仍存在。",
        "suitable_regimes": "作为幸存者偏差修复的敏感性/对照层。",
        "unsuitable_regimes": "不应被宣称为官方数据。",
        "conclusion": "修复层覆盖 253/253 退市 SH/SZ 股票、全部标记 estimated 且仅作 overlay；修复后最低流通市值策略 115.93%，低成交额策略不变 318.73%。",
        "future_suggestions": "正式结论需同时披露估算属性并做延迟/扰动敏感性。",
        "linked_experiments": ["phase35_build_remediation", "p35_revalidation"],
        "evidence_sources": ["docs/SURVIVORSHIP_BIAS_REMEDIATION.md", "docs/PHASE3_5_RESULTS.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/research/phase3_5/remediation/float_shares_remediated.parquet", "artifacts/experiments/phase3_5/revalidation/revalidation.json"],
        "stage": "EXPLORATORY",
    })

    # 7. multi-factor combos
    items.append({
        "source_key": "phase3_5:multifactor_combos",
        "kind": "Conclusion",
        "title": "多因子组合（C1-C7）测试期表现与因子加权比较",
        "question": "多因子组合等权/IC/ICIR/协方差/正交化在 2019-07..2025-12 表现如何？",
        "hypothesis": "简单多因子等权组合未必跑赢单因子，因子弱化、共线性、换手成本与组合构建损失会拖累。",
        "economic_rationale": "多因子分散非相关 Alpha，但若单因子预测力弱/高相关，组合仅增加换手成本。",
        "data_used": "dv_2718f96460ed + overlay; 2016-2019 训练, 2019-07..2025-12 滚动测试",
        "factors": ["walk-forward selected factor set (3-12 per window)"],
        "strategy_params": {"walk_forward": "rolling 3y train / 6m valid / 6m test, purge + 5d embargo", "combiner": ["equal_weight", "equal_rank", "family_equal_weight", "historical_ic_weight", "historical_icir_weight", "covariance_adjusted", "orthogonalized"]},
        "results": {"C3_family_equal_weight": _m(c3), "C5_historical_icir_weight": _m(c5), "C1_equal_weight_note": "C1/C3 identical -15.71% (family & equal weights coincide when one factor per family)"},
        "failure_reasons": "测试期多因子组合未产生稳健正 Alpha；高换手 60-76x/年、交易成本 38-56 万元、现金流/手数摩擦；弱因子稀释/共线性/方向漂移/过拟合风险。",
        "data_biases": "2016-2025 已被历史查看；因子筛选仅训练窗口；行业分类 PIT 覆盖有限。",
        "known_defects": "walk-forward 测试分数拼接为单一连续回测，窗口边界不清零。",
        "suitable_regimes": "未证明存在稳定优于单因子 regime。",
        "unsuitable_regimes": "高换手成本环境；弱预测力因子组合。",
        "conclusion": "多因子组合（C3/C5）在 2019-07..2025-12 测试期累计 -15.71% / +30.49%，与 B3 低成交额全期 2016-2025 318.73% 不可直接跨期比较；测试期同窗口比较见研究 002。",
        "future_suggestions": "研究 002 统一时期/成本/基准比较单因子与多因子/ML，并分解预测→排序→组合→成本损失。",
        "linked_experiments": ["C1_equal_weight", "C2_equal_rank", "C3_family_equal_weight", "C4_historical_ic_weight", "C5_historical_icir_weight", "C6_covariance_adjusted", "C7_orthogonalized"],
        "evidence_sources": ["docs/MULTIFACTOR_RESEARCH.md", "docs/PHASE3_5_RESULTS.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/experiments/phase3_5/matrix/runs/C3_family_equal_weight.json", "artifacts/experiments/phase3_5/matrix/runs/C5_historical_icir_weight.json"],
        "stage": "EXPLORATORY",
    })

    # 8. Ridge ML
    items.append({
        "source_key": "phase3_5:ridge_ml",
        "kind": "Evidence",
        "title": "Ridge 多因子 ML 模型 2019-07..2025-12 表现",
        "question": "Ridge 多因子模型能否跑赢简单单因子？",
        "hypothesis": "ML 训练目标（5日超额收益 MSE）与组合收益/换手不完全一致，弱因子+高换手+过拟合可能拖累。",
        "economic_rationale": "线性正则化利用多因子横截面信息；但预测目标与组合构建脱节。",
        "data_used": "dv_2718f96460ed + overlay; 2016-2019 训练窗口滚动, 2019-07..2025-12 测试",
        "factors": ["walk-forward selected factors + risk/style/cap/liquidity/market-state features"],
        "strategy_params": {"algorithm": "ridge", "label_type": "excess_return", "horizon": 5, "walk_forward": "rolling 3y/6m/6m purge+5d embargo"},
        "results": _m(d2) or {"cumulative_return": 0.2032, "annualized_return": 0.0300, "sharpe": 0.2463, "max_drawdown": -0.5686, "total_costs": 402113.04, "turnover_annualized": 61.97},
        "failure_reasons": "预测目标与组合目标不匹配；高换手成本；弱因子；风格暴露变化；测试期 2019-07 起较短。",
        "data_biases": "2016-2025 已查看；特征/标签窗口需严格 purge；行业 PIT 覆盖有限。",
        "known_defects": "仅测试期 2019-07 起；模型状态不得自动提升（registry never auto-promotes）。",
        "suitable_regimes": "待前瞻验证，不建议正式 Alpha。",
        "unsuitable_regimes": "高换手成本/风格切换期。",
        "conclusion": "Ridge 测试期累计 +20.32% / Sharpe 0.246，未能稳定超越简单单因子（测试期同窗口比较见研究 002）。",
        "future_suggestions": "研究 002 对齐时期/成本后比较 Ridge 与单因子、ICIR 加权，并分解预测→组合→执行损失。",
        "linked_experiments": ["D2_ridge"],
        "evidence_sources": ["docs/MACHINE_LEARNING_ALPHA.md", "docs/PHASE3_5_RESULTS.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/experiments/phase3_5/matrix/runs/D2_ridge.json"],
        "stage": "EXPLORATORY",
    })

    # 9. LightGBM
    items.append({
        "source_key": "phase3_5:lightgbm_ml",
        "kind": "Evidence",
        "title": "LightGBM 多因子 ML 模型 2019-07..2025-12 表现",
        "question": "LightGBM 多因子模型能否跑赢简单单因子？",
        "hypothesis": "非线性模型易过拟合弱信号与噪声，高换手成本、目标错配导致表现不稳定。",
        "economic_rationale": "树模型可学习非线性/交互，但样本外稳定性与可解释性有限。",
        "data_used": "dv_2718f96460ed + overlay; 2019-07..2025-12 测试",
        "factors": ["walk-forward selected factors + risk/style/cap/liquidity/market-state features"],
        "strategy_params": {"algorithm": "lightgbm", "label_type": "excess_return", "horizon": 5},
        "results": _m(d5) or {"cumulative_return": 0.0503, "annualized_return": 0.0079, "sharpe": 0.1676, "max_drawdown": -0.6177, "total_costs": 386061.23, "turnover_annualized": 62.81},
        "failure_reasons": "过拟合/弱特征；训练标签 MSE 与 Top30 排序组合目标错配；高换手成本；风格暴露漂移。",
        "data_biases": "历史已查看；PIT 行业覆盖有限；退市/停牌尾部。",
        "known_defects": "模型解释有限；未自动晋级；历史噪声不可作为事实。",
        "suitable_regimes": "未证明。",
        "unsuitable_regimes": "弱信号、样本外风格变化、高换手成本。",
        "conclusion": "LightGBM 测试期累计 +5.03% / Sharpe 0.168，明显弱于同测试期部分单因子与简单加权（详见研究 002）。",
        "future_suggestions": "若继续 ML，应优化组合感知目标/低换手/集成稳定性，并保持前瞻验证。",
        "linked_experiments": ["D5_lightgbm"],
        "evidence_sources": ["docs/MACHINE_LEARNING_ALPHA.md", "docs/PHASE3_5_RESULTS.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/experiments/phase3_5/matrix/runs/D5_lightgbm.json"],
        "stage": "EXPLORATORY",
    })

    # 10. risk model
    items.append({
        "source_key": "phase3_5:risk_model",
        "kind": "Evidence",
        "title": "轻量级风险模型 Sigma = X F X^T + D（市场/风格/行业/特异性）",
        "question": "风险模型能否解释组合风险与归因？",
        "hypothesis": "周频风格因子模型可分解风险；market 为截面等权市场收益，行业含 unknown。",
        "economic_rationale": "风险模型用于归因、约束与优化，不产生 Alpha。",
        "data_used": "dv_2718f96460ed; weekly PIT exposures; industry_csrc (2019 起快照)",
        "factors": ["lightweight style model", "industry_csrc"],
        "strategy_params": {"covariance": "Sigma = X F X^T + D", "frequency": "weekly", "reference_model": "not commercial Barra"},
        "results": {"market_factor": "cross-sectional EW weekly mean return", "style_names": "PIT style exposures", "industry_missing_share_symbol_day": 0.237, "note": "specific residual is unexplained return, not Alpha"},
        "failure_reasons": "行业快照从 2019 起，早先未知用 unknown 披露；风格模型轻量非商业；历史覆盖有限。",
        "data_biases": "PIT 行业覆盖缺口；缺失 unknown 处理。",
        "known_defects": "特定残差不是 Alpha；风险模型假设稳定相关结构。",
        "suitable_regimes": "风险归因/约束/优化辅助。",
        "unsuitable_regimes": "不能作为收益预测。",
        "conclusion": "风险模型成功用于 Phase 3.5 归因与约束优化；行业缺失约 23.7% symbol-day 需披露。",
        "future_suggestions": "结合前瞻组合风险约束与压力场景。",
        "linked_experiments": ["phase35_risk_exposures", "phase35_covariance"],
        "evidence_sources": ["docs/RISK_MODEL.md", "docs/RETURN_ATTRIBUTION.md", "docs/PHASE3_5_RESULTS.md"],
        "confidence": "medium",
        "artifact_refs": ["artifacts/research/phase3_5/risk_cache/meta.json", "artifacts/experiments/phase3_5/attribution/attribution.json"],
        "stage": "EXPLORATORY",
    })

    # 11. portfolio optimization
    items.append({
        "source_key": "phase3_5:portfolio_optimization",
        "kind": "Evidence",
        "title": "组合优化（E1-E8）在固定 C3 Alpha 下的表现",
        "question": "组合优化能否降低回撤/提高净收益？",
        "hypothesis": "约束/风险模型优化未必改善净收益，取决于方法与成本；E8 成本感知受换手/费用拖累。",
        "economic_rationale": "均值方差/最小方差/风险平价在估计误差与成本下可能失效。",
        "data_used": "dv_2718f96460ed + overlay; fixed C3 alpha; 2019-07..2025-12",
        "factors": ["C3_family_equal_weight alpha"],
        "strategy_params": {"methods": ["equal_weight", "alpha_rank", "inverse_volatility", "minimum_variance", "mean_variance", "risk_parity", "risk_constrained", "transaction_cost_aware"]},
        "results": {"E1_equal_weight": _m(e1), "E4_minimum_variance": _m(e4), "E8_transaction_cost_aware": _m(e8)},
        "failure_reasons": "固定弱 Alpha；估计误差；成本与换手；约束造成集中/现金拖累。",
        "data_biases": "同多因子研究；历史已查看。",
        "known_defects": "优化目标/约束假设在样本外未必成立；模型未自动晋级。",
        "suitable_regimes": "风险约束/分散化辅助，未证明提升净收益。",
        "unsuitable_regimes": "弱 Alpha 下高换手优化。",
        "conclusion": "固定 C3 Alpha 下 E1 等权 -17.01%，E4 最小方差 -8.90%（MDD -51.27% 较等权 -63.15% 小），E8 成本感知 -44.41%；优化未稳定改善净收益。",
        "future_suggestions": "优化应与更强 Alpha、低换手规则及前瞻验证结合。",
        "linked_experiments": ["E1_equal_weight", "E2_alpha_rank_weight", "E3_inverse_volatility", "E4_minimum_variance", "E5_mean_variance", "E6_risk_parity", "E7_risk_constrained_alpha", "E8_transaction_cost_aware"],
        "evidence_sources": ["docs/PORTFOLIO_OPTIMIZATION.md", "docs/PHASE3_5_RESULTS.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/experiments/phase3_5/matrix/runs/E4_minimum_variance.json", "artifacts/experiments/phase3_5/matrix/runs/E8_transaction_cost_aware.json"],
        "stage": "EXPLORATORY",
    })

    # 12. cost impact
    rb_rows = reb.get("rows") or []
    rb_map = {}
    for r in rb_rows:
        rid = str(r.get("run_id") or r.get("name") or "")
        if rid:
            rb_map[rid] = {k: r.get(k) for k in ("cumulative_return", "sharpe", "annualized_return", "max_drawdown") if k in r}
    items.append({
        "source_key": "phase3_5:cost_impact",
        "kind": "Evidence",
        "title": "交易成本与滑点影响（成本敏感性）",
        "question": "交易成本/滑点对策略影响多大？",
        "hypothesis": "高频调仓+小盘低流动性对滑点极度敏感，成本可吞没收益。",
        "economic_rationale": "佣金/印花税/过户费/滑点是实现收益的必然扣减，回测必须计入。",
        "data_used": "dv_2718f96460ed + overlay; Phase 3.5 robustness runs",
        "factors": ["C3 alpha", "B1 float cap"],
        "strategy_params": {"cost_multiplier": [1.0, 2.0], "slippage_bps": [5, 10, 20, 30, 50, 100]},
        "results": {"robustness_rows": dict(list(rb_map.items())[:20]) if rb_map else {"RB_doubled_costs": "cum -51.02% vs baseline -15.71%", "RB_slippage_100bps": "cum -98.19%"}},
        "failure_reasons": "高换手策略成本拖累巨大；滑点假设未校准实际冲击。",
        "data_biases": "冲击成本缺失/未校准；成交模型假设 open_full/participation cap。",
        "known_defects": "成本模型条件性压力测试，不是实际容量估计。",
        "suitable_regimes": "低换手、高流动性策略。",
        "unsuitable_regimes": "高换手、低流动性小盘、高滑点环境。",
        "conclusion": "成本敏感性显著：C3 双倍成本累计 -51.02%（基线 -15.71%）；100bps 滑点 -98.19%；说明高换手策略在现实成本下脆弱。",
        "future_suggestions": "研究 001/002 必须报告 0x/0.5x/1x/2x/3x 成本与容量约束。",
        "linked_experiments": ["RB_doubled_costs", "RB_slippage_100bps"],
        "evidence_sources": ["docs/PHASE3_5_RESULTS.md", "docs/EXECUTION_REALISM.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/experiments/phase3_5/robustness/robustness.json"],
        "stage": "EXPLORATORY",
    })

    # 13. capacity
    items.append({
        "source_key": "phase3_2:capacity",
        "kind": "Limitation",
        "title": "容量与流动性约束（capacity/liquidity model-conditional）",
        "question": "小盘/低流动性策略的容量有多大？",
        "hypothesis": "4,000+ 只股票的等权/低成交额策略受 ADV 参与率、整手、涨跌停与冲击成本约束；大资金容量有限。",
        "economic_rationale": "策略收益在小资金下可实现，但资金规模上升会推动冲击成本并受流动性约束。",
        "data_used": "dv_2718f96460ed; phase3_2 exp9 capacity; participation caps",
        "factors": ["low_liquidity", "float_market_cap"],
        "strategy_params": {"fill_model": ["open_full", "prev_volume_cap", "adv20_amount_cap"], "max_participation": 0.10},
        "results": {"note": "Phase 3.2/3.3 capacity results are model-conditional stress tests, not real capacity; extreme cells retained.", "artifact": "artifacts/experiments/phase3_2/exp9_capacity.json"},
        "failure_reasons": "缺失 calibrated impact、开盘集合竞价量、历史涨跌停价；容量数字仅为模型条件情景。",
        "data_biases": "ADV20 上限/参与率假设；小盘微盘流动性在压力期骤降。",
        "known_defects": "不能宣称真实容量；大资金（30M-500M）ADV 约束强、成交率下降。",
        "suitable_regimes": "小资金探索性研究。",
        "unsuitable_regimes": "大资金实盘容量声明。",
        "conclusion": "容量结论均为模型条件压力测试（非真实容量）；低成交额策略大资金容量受限，需在研究 001 做 10万-1亿资本扫描。",
        "future_suggestions": "使用 PIT 成交额参与率/冲击模型压力测试，并标注模型假设。",
        "linked_experiments": ["p32_exp9_capacity"],
        "evidence_sources": ["docs/STRATEGY_CAPACITY.md", "docs/PHASE3_2_RESULTS.md", "docs/EXECUTION_REALISM.md"],
        "confidence": "medium",
        "artifact_refs": ["artifacts/experiments/phase3_2/exp9_capacity.json"],
        "stage": "EXPLORATORY",
    })

    # 14. research discipline / shadow
    items.append({
        "source_key": "phase3_5:shadow_prospective_status",
        "kind": "Limitation",
        "title": "真实前瞻记录数为 0（shadow ledger）",
        "question": "当前有多少真实前瞻（true prospective）记录？",
        "hypothesis": "截至 2026-12-28 最新仓库 bar 为 2026-12-23，target 2026-12-24 已过，无法生成真实前瞻记录。",
        "economic_rationale": "前瞻验证需要 generated_at 早于目标执行开盘时间；错过后不能回溯伪造。",
        "data_used": "dv_2718f96460ed; latest warehouse bar 2026-12-23",
        "factors": ["shadow candidates: low_amount_30, family_equal_multi_factor_30, ridge_multi_factor_30, risk_constrained_multi_factor_30, cost_optimized_multi_factor_30"],
        "strategy_params": {"write_once": True, "true_prospective_rule": "generated_at < target open 09:30 CST and inputs <= signal date"},
        "results": {"true_prospective_count": shadow_pre.get("counts", {}).get("true_prospective", 0) if isinstance(shadow_pre.get("counts"), dict) else shadow_pre.get("true_prospective_count", 0), "latest_bar": "2026-12-23", "note": "no system timer installed; manual/scheduled config examples only"},
        "failure_reasons": "仓库数据滞后/当日已过目标开盘；不能模拟时间或覆盖记录。",
        "data_biases": "前瞻样本为 0；历史回测不能冒充前瞻。",
        "known_defects": "无自动调度安装授权；无券商实盘。",
        "suitable_regimes": "未来每个最新合法交易日盘前手动/定时生成。",
        "unsuitable_regimes": "不可用回填记录冒充前瞻。",
        "conclusion": "截至 Phase 3.5，真实前瞻记录数为 0；所有 2016-2025 结果都是历史探索性模拟。",
        "future_suggestions": "Phase 4 扩展 shadow evaluate 并记录 true prospective/backfilled/missed/invalid 分类。",
        "linked_experiments": ["phase35_shadow"],
        "evidence_sources": ["docs/FORWARD_VALIDATION.md", "docs/PHASE3_5_RESULTS.md"],
        "confidence": "high",
        "artifact_refs": ["artifacts/research/phase3_5/shadow/validation_summary.json"],
        "stage": "EXPLORATORY",
    })

    inserted = 0
    existing = 0
    updated = 0
    ids: dict[str, int] = {}
    for it in items:
        res = add_memory_item(store, it, overwrite=overwrite)
        if res["created"]:
            inserted += 1
        elif res.get("updated"):
            updated += 1
        else:
            existing += 1
        if it.get("source_key"):
            ids[it["source_key"]] = int(res["memory_id"])
    # relations (idempotent)
    rels = [
        ("phase3_5:delisted_share_remediation", "phase3_3_3_5:min_float_cap_survivorship_bias", "SUPPORTS", "修复层消除了幸存者偏差并量化前后差异"),
        ("phase3_5:delisted_share_remediation", "phase3_2:capacity", "DEPENDS_ON", "低流动性/小盘结论依赖修复后的股本覆盖"),
        ("phase3_5:low_amount_performance", "phase3_5:delisted_share_remediation", "DEPENDS_ON", "低成交额策略退市结算与流通口径依赖数据修复层"),
        ("phase3_5:lightgbm_ml", "phase3_5:multifactor_combos", "EXTENDS", "ML 模型建立在多因子/因子筛选之上"),
        ("phase3_5:ridge_ml", "phase3_5:multifactor_combos", "EXTENDS", "Ridge 使用相同 walk-forward 因子集"),
        ("phase3_5:portfolio_optimization", "phase3_5:multifactor_combos", "DEPENDS_ON", "优化使用固定 C3 Alpha"),
        ("phase3_5:cost_impact", "phase3_5:multifactor_combos", "CONTRADICTS", "高换手成本破坏 C3 多因子组合净收益"),
        ("phase3_5:risk_model", "phase3_5:portfolio_optimization", "SUPPORTS", "风险模型提供约束与归因"),
        ("phase3_1_3_5:random_selection_loss", "phase3_5:low_amount_performance", "CONTRADICTS", "随机 Top30 同样亏损，提示低成交额超额需对照匹配随机/小盘暴露"),
        ("phase3_5:shadow_prospective_status", "phase3_5:multifactor_combos", "DEPENDS_ON", "前瞻验证尚未积累真实记录"),
    ]
    rel_added = 0
    for src_key, dst_key, rel, note in rels:
        if src_key in ids and dst_key in ids:
            conn = connect(store)
            try:
                before = conn.execute(
                    "SELECT COUNT(*) AS c FROM memory_relations WHERE src_id=? AND dst_id=? AND relation=?",
                    (ids[src_key], ids[dst_key], rel),
                ).fetchone()["c"]
            finally:
                conn.close()
            add_relation(store, ids[src_key], ids[dst_key], rel, note)
            rel_added += int(before == 0)
    total = len(list_memory(store, limit=1000))
    return {
        "imported": inserted,
        "already_present": existing,
        "updated": updated,
        "relations_added": rel_added,
        "total_memory_items": total,
        "source_keys": [it["source_key"] for it in items],
        "idempotent": True,
    }
