"""Local structured paper knowledge base (SQLite, no vector DB).

Entities: Paper, Author, ResearchQuestion, Hypothesis, Equation, Factor, Dataset,
Methodology, Experiment, Result, Evidence, Limitation, Replication, ResearchGap.
Relations: CITES, EXTENDS, CONTRADICTS, SUPPORTS, REPLICATES, USES_FACTOR,
USES_DATASET, DERIVED_FROM, SUPERSEDES, RELATED_TO.

All entities/relations carry ``claim_type`` distinguishing original paper
content (``original_paper``), local QuantLab results (``quantlab_local``),
agent inference (``agent_inference``) and unverified hypotheses
(``unverified_hypothesis``). Conclusions cite evidence ids.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import sqlite3
from typing import Any

from quantlab.papers import papers_root
from quantlab.papers.planner import load_plan
from quantlab.papers.registry import PaperRegistry
from quantlab.papers.understanding import load_understanding

ENTITY_TYPES = (
    "Paper", "Author", "ResearchQuestion", "Hypothesis", "Equation", "Factor",
    "Dataset", "Methodology", "Experiment", "Result", "Evidence", "Limitation",
    "Replication", "ResearchGap",
)
RELATIONS = (
    "CITES", "EXTENDS", "CONTRADICTS", "SUPPORTS", "REPLICATES", "USES_FACTOR",
    "USES_DATASET", "DERIVED_FROM", "SUPERSEDES", "RELATED_TO",
)
CLAIM_TYPES = ("original_paper", "quantlab_local", "agent_inference", "unverified_hypothesis")


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class KnowledgeBase:
    def __init__(self, settings_or_store: Any):
        self.root = papers_root(settings_or_store)
        self.db_path = self.root / "knowledge.sqlite"
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        con = sqlite3.connect(str(self.db_path), timeout=30.0)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        return con

    def _init_db(self) -> None:
        con = self._connect()
        con.executescript(
            """
            CREATE TABLE IF NOT EXISTS entities (
              entity_id TEXT PRIMARY KEY,
              entity_type TEXT NOT NULL,
              name TEXT NOT NULL,
              paper_id TEXT,
              claim_type TEXT,
              evidence_ids_json TEXT,
              data_json TEXT,
              created_at TEXT
            );
            CREATE TABLE IF NOT EXISTS relations (
              relation_id TEXT PRIMARY KEY,
              src_id TEXT NOT NULL,
              rel TEXT NOT NULL,
              dst_id TEXT NOT NULL,
              paper_id TEXT,
              claim_type TEXT,
              evidence_ids_json TEXT,
              note TEXT,
              created_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_ent_type ON entities(entity_type);
            CREATE INDEX IF NOT EXISTS idx_ent_paper ON entities(paper_id);
            CREATE INDEX IF NOT EXISTS idx_rel_src ON relations(src_id);
            CREATE INDEX IF NOT EXISTS idx_rel_dst ON relations(dst_id);
            """
        )
        con.commit()
        con.close()

    # ------------------------------------------------------------ primitives
    def _eid(self, entity_type: str, name: str, paper_id: str | None) -> str:
        key = f"{entity_type}|{paper_id or ''}|{name.strip().lower()}"
        return hashlib.sha256(key.encode()).hexdigest()[:16]

    def add_entity(
        self, entity_type: str, name: str, *, paper_id: str | None = None,
        claim_type: str = "original_paper", evidence_ids: list[str] | None = None,
        data: dict[str, Any] | None = None, entity_id: str | None = None,
    ) -> dict[str, Any]:
        if entity_type not in ENTITY_TYPES:
            raise ValueError(f"unknown entity type {entity_type}")
        if claim_type not in CLAIM_TYPES:
            raise ValueError(f"unknown claim_type {claim_type}")
        eid = entity_id or self._eid(entity_type, name, paper_id)
        con = self._connect()
        con.execute(
            """INSERT INTO entities(entity_id,entity_type,name,paper_id,claim_type,evidence_ids_json,data_json,created_at)
               VALUES (?,?,?,?,?,?,?,?)
               ON CONFLICT(entity_id) DO UPDATE SET name=excluded.name, claim_type=excluded.claim_type,
                 evidence_ids_json=excluded.evidence_ids_json, data_json=excluded.data_json""",
            (eid, entity_type, name, paper_id, claim_type, json.dumps(evidence_ids or []), json.dumps(data or {}, default=str), _now()),
        )
        con.commit()
        con.close()
        return self.get_entity(eid) or {}

    def get_entity(self, entity_id: str) -> dict[str, Any] | None:
        con = self._connect()
        row = con.execute("SELECT * FROM entities WHERE entity_id=?", (entity_id,)).fetchone()
        con.close()
        return self._row(row) if row else None

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        d["evidence_ids"] = json.loads(d.pop("evidence_ids_json") or "[]")
        d["data"] = json.loads(d.pop("data_json") or "{}")
        return d

    def find(self, name_or_id: str, *, entity_type: str | None = None) -> dict[str, Any] | None:
        ent = self.get_entity(name_or_id)
        if ent is not None:
            return ent
        con = self._connect()
        if entity_type:
            row = con.execute("SELECT * FROM entities WHERE entity_type=? AND lower(name)=lower(?)", (entity_type, name_or_id)).fetchone()
        else:
            row = con.execute("SELECT * FROM entities WHERE lower(name)=lower(?)", (name_or_id,)).fetchone()
        if row is None:
            row = con.execute("SELECT * FROM entities WHERE lower(paper_id)=lower(?) ORDER BY CASE entity_type WHEN 'Paper' THEN 0 ELSE 1 END LIMIT 1", (name_or_id,)).fetchone()
        con.close()
        return self._row(row) if row else None

    def add_relation(
        self, src_id: str, rel: str, dst_id: str, *, paper_id: str | None = None,
        claim_type: str = "quantlab_local", evidence_ids: list[str] | None = None,
        note: str | None = None,
    ) -> dict[str, Any]:
        if rel not in RELATIONS:
            raise ValueError(f"unknown relation {rel}")
        if claim_type not in CLAIM_TYPES:
            raise ValueError(f"unknown claim_type {claim_type}")
        for end in (src_id, dst_id):
            if self.get_entity(end) is None:
                raise KeyError(f"relation endpoint entity does not exist: {end}")
        rid = hashlib.sha256(f"{src_id}|{rel}|{dst_id}".encode()).hexdigest()[:16]
        con = self._connect()
        con.execute(
            """INSERT OR REPLACE INTO relations(relation_id,src_id,rel,dst_id,paper_id,claim_type,evidence_ids_json,note,created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (rid, src_id, rel, dst_id, paper_id, claim_type, json.dumps(evidence_ids or []), note, _now()),
        )
        con.commit()
        con.close()
        return self.get_relation(rid) or {}

    def get_relation(self, relation_id: str) -> dict[str, Any] | None:
        con = self._connect()
        row = con.execute("SELECT * FROM relations WHERE relation_id=?", (relation_id,)).fetchone()
        con.close()
        if row is None:
            return None
        d = dict(row)
        d["evidence_ids"] = json.loads(d.pop("evidence_ids_json") or "[]")
        return d

    # ------------------------------------------------------------ queries
    def search(self, query: str = "", *, entity_type: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        q = (query or "").strip().lower()
        con = self._connect()
        rows = con.execute("SELECT * FROM entities ORDER BY entity_type, name").fetchall()
        con.close()
        out = []
        for r in rows:
            e = self._row(r)
            if entity_type and e["entity_type"] != entity_type:
                continue
            blob = f"{e['name']} {e['paper_id'] or ''} {json.dumps(e['data'], default=str)}".lower()
            if q and not all(tok in blob for tok in q.split()):
                continue
            out.append(e)
            if len(out) >= limit:
                break
        return out

    def show(self, name_or_id: str) -> dict[str, Any] | None:
        ent = self.find(name_or_id)
        if ent is None:
            return None
        con = self._connect()
        out_r = con.execute("SELECT * FROM relations WHERE src_id=? ORDER BY rel", (ent["entity_id"],)).fetchall()
        in_r = con.execute("SELECT * FROM relations WHERE dst_id=? ORDER BY rel", (ent["entity_id"],)).fetchall()
        con.close()
        rels = []
        for r in out_r:
            d = dict(r)
            d["evidence_ids"] = json.loads(d.pop("evidence_ids_json") or "[]")
            dst = self.get_entity(d["dst_id"])
            rels.append({"direction": "out", **d, "other": {"entity_id": d["dst_id"], "name": dst["name"] if dst else None, "entity_type": dst["entity_type"] if dst else None}})
        for r in in_r:
            d = dict(r)
            d["evidence_ids"] = json.loads(d.pop("evidence_ids_json") or "[]")
            src = self.get_entity(d["src_id"])
            rels.append({"direction": "in", **d, "other": {"entity_id": d["src_id"], "name": src["name"] if src else None, "entity_type": src["entity_type"] if src else None}})
        return {"entity": ent, "relations": rels}

    def related(self, name_or_id: str, *, rel: str | None = None) -> list[dict[str, Any]]:
        s = self.show(name_or_id)
        if s is None:
            return []
        return [r for r in s["relations"] if rel is None or r["rel"] == rel]

    def factors(self) -> list[dict[str, Any]]:
        ents = self.search("", entity_type="Factor")
        out = []
        for e in ents:
            con = self._connect()
            rels = con.execute("SELECT * FROM relations WHERE rel='USES_FACTOR' AND dst_id=?", (e["entity_id"],)).fetchall()
            con.close()
            papers = []
            for r in rels:
                src = self.get_entity(r["src_id"])
                if src and src["entity_type"] == "Paper":
                    papers.append(src["paper_id"] or src["name"])
            out.append({**e, "papers": sorted(set(papers))})
        return out

    def contradictions(self) -> list[dict[str, Any]]:
        con = self._connect()
        rows = con.execute("SELECT * FROM relations WHERE rel IN ('CONTRADICTS','SUPPORTS') ORDER BY rel, src_id").fetchall()
        con.close()
        out = []
        for r in rows:
            d = dict(r)
            d["evidence_ids"] = json.loads(d.pop("evidence_ids_json") or "[]")
            src = self.get_entity(d["src_id"])
            dst = self.get_entity(d["dst_id"])
            out.append({"relation_id": d["relation_id"], "rel": d["rel"], "src": src, "dst": dst, "paper_id": d["paper_id"], "claim_type": d["claim_type"], "evidence_ids": d["evidence_ids"], "note": d["note"]})
        return out

    def gaps(self) -> list[dict[str, Any]]:
        ents = self.search("", entity_type="ResearchGap")
        out = []
        for e in ents:
            out.append({**e, "sources": [r for r in self.related(e["entity_id"])]})
        return out

    def stats(self) -> dict[str, Any]:
        con = self._connect()
        ecounts = {r["entity_type"]: r["n"] for r in con.execute("SELECT entity_type, COUNT(*) n FROM entities GROUP BY entity_type").fetchall()}
        rcounts = {r["rel"]: r["n"] for r in con.execute("SELECT rel, COUNT(*) n FROM relations GROUP BY rel").fetchall()}
        con.close()
        return {"n_entities": sum(ecounts.values()), "n_relations": sum(rcounts.values()), "entities_by_type": ecounts, "relations_by_type": rcounts}

    def clear(self) -> None:
        con = self._connect()
        con.execute("DELETE FROM relations")
        con.execute("DELETE FROM entities")
        con.commit()
        con.close()


# ------------------------------------------------------------ population
def populate_from_registry(kb: KnowledgeBase, registry: PaperRegistry, *, study_configs: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """(Re)build KB entities/relations from registry + plans + study configs."""
    kb.clear()
    configs = study_configs or {}
    for p in registry.list_papers():
        pid = p["paper_id"]
        paper_ent = kb.add_entity("Paper", p.get("title") or pid, paper_id=pid, claim_type="original_paper", entity_id=f"paper:{pid}", data={
            "year": p.get("publication_year"), "doi": p.get("doi"), "journal": p.get("journal"),
            "market": p.get("market"), "source_url": p.get("source_url"), "license": p.get("license"),
            "local_file": bool(p.get("local_file")), "extraction_status": p.get("extraction_status"),
            "replication_status": p.get("replication_status"),
        })
        for a in p.get("authors") or []:
            ae = kb.add_entity("Author", str(a), paper_id=pid, claim_type="original_paper")
            kb.add_relation(paper_ent["entity_id"], "DERIVED_FROM", ae["entity_id"], paper_id=pid, claim_type="original_paper", note="authorship")
        for ev in registry.list_evidence(pid):
            ee = kb.add_entity("Evidence", ev["evidence_id"], paper_id=pid, claim_type="original_paper", entity_id=f"evidence:{ev['evidence_id']}", data={
                "evidence_type": ev.get("evidence_type"), "page_number": ev.get("page_number"),
                "section": ev.get("section"), "equation_number": ev.get("equation_number"),
                "table_number": ev.get("table_number"), "source_hash": ev.get("source_hash"),
                "extraction_method": ev.get("extraction_method"), "verification_status": ev.get("verification_status"),
                "source_text_excerpt": (ev.get("source_text") or "")[:300],
            })
            kb.add_relation(ee["entity_id"], "RELATED_TO", paper_ent["entity_id"], paper_id=pid, claim_type="original_paper")
        und = load_understanding(registry, pid)
        if und:
            for key in ("research_question", "economic_rationale", "hypotheses", "null_hypothesis", "paper_limitations", "limitations"):
                f = (und.get("fields") or {}).get(key)
                if not f or f.get("status") == "MISSING":
                    continue
                etype = {"research_question": "ResearchQuestion", "economic_rationale": "Methodology", "hypotheses": "Hypothesis", "null_hypothesis": "Hypothesis", "limitations": "Limitation", "paper_limitations": "Limitation"}.get(key, "Methodology")
                val = f.get("value")
                name = val if isinstance(val, str) else json.dumps(val, ensure_ascii=False)[:200]
                ent = kb.add_entity(etype, name, paper_id=pid, claim_type=f.get("claim_type", "original_paper"), evidence_ids=f.get("evidence_ids") or [], data={"field": key, "status": f.get("status")})
                kb.add_relation(paper_ent["entity_id"], "RELATED_TO", ent["entity_id"], paper_id=pid, claim_type="original_paper")
        plan = load_plan(registry, pid)
        if plan:
            rep = kb.add_entity("Replication", f"{pid} replication ({plan.get('classification')})", paper_id=pid, claim_type="quantlab_local", entity_id=f"replication:{pid}", data={
                "classification": plan.get("classification"), "is_formal_original_market_replication": plan.get("is_formal_original_market_replication"),
                "dimensions": {k: v.get("status") for k, v in (plan.get("dimensions") or {}).items()},
            })
            rel_type = "REPLICATES" if plan.get("classification") in ("EXACT_REPLICATION", "CLOSE_REPLICATION") else "RELATED_TO"
            kb.add_relation(rep["entity_id"], rel_type, paper_ent["entity_id"], paper_id=pid, claim_type="quantlab_local", note=f"classification={plan.get('classification')}; cross-market tests do not replicate original-market results" if rel_type != "REPLICATES" else "replication")
            for g in plan.get("data_gaps") or []:
                ge = kb.add_entity("ResearchGap", f"{pid}: {g['dimension']} {g['status']}", paper_id=pid, claim_type="agent_inference", data=g)
                kb.add_relation(ge["entity_id"], "DERIVED_FROM", paper_ent["entity_id"], paper_id=pid, claim_type="agent_inference")
        cfg = configs.get(pid)
        if cfg:
            _populate_counts(kb, paper_ent, pid, cfg)
    return kb.stats()


def _populate_counts(kb: KnowledgeBase, paper_ent: dict[str, Any], pid: str, cfg: dict[str, Any]) -> None:
    pid_ent = paper_ent["entity_id"]
    for f in cfg.get("formulas") or []:
        fid = f.get("formula_id")
        if not fid:
            continue
        ent = kb.add_entity("Equation", f"{pid}: {fid}", paper_id=pid, claim_type="original_paper", evidence_ids=f.get("evidence_ids") or [], entity_id=f"equation:{pid}:{fid}", data={
            "equation_number": f.get("equation_number"), "page_number": f.get("page_number"),
            "math": f.get("math"), "quantlab_expression": f.get("quantlab_expression"),
        })
        kb.add_relation(ent["entity_id"], "DERIVED_FROM", pid_ent, paper_id=pid, claim_type="original_paper")
        for var in f.get("variables") or []:
            qf = var.get("quantlab_field")
            if qf and isinstance(qf, str):
                kb.add_entity("Dataset", qf, paper_id=pid, claim_type="original_paper", data={"paper_symbol": var.get("paper_symbol"), "units": var.get("units")})
                de = kb.find(qf, entity_type="Dataset")
                if de:
                    kb.add_relation(ent["entity_id"], "USES_DATASET", de["entity_id"], paper_id=pid, claim_type="original_paper")
    for factor in cfg.get("factors") or []:
        name = factor.get("name") or factor.get("factor_id")
        if not name:
            continue
        fe = kb.add_entity("Factor", str(name), paper_id=pid, claim_type="original_paper", evidence_ids=factor.get("evidence_ids") or [], data=factor)
        kb.add_relation(pid_ent, "USES_FACTOR", fe["entity_id"], paper_id=pid, claim_type="original_paper")
        for ds in factor.get("datasets") or []:
            de = kb.add_entity("Dataset", str(ds), paper_id=pid, claim_type="original_paper")
            kb.add_relation(fe["entity_id"], "USES_DATASET", de["entity_id"], paper_id=pid, claim_type="original_paper")
    for rel in cfg.get("relations") or []:
        src = kb.find(str(rel.get("src")), entity_type=rel.get("src_type")) or (kb.get_entity(str(rel.get("src"))))
        dst = kb.find(str(rel.get("dst")), entity_type=rel.get("dst_type")) or (kb.get_entity(str(rel.get("dst"))))
        if src and dst:
            kb.add_relation(src["entity_id"], str(rel.get("rel")), dst["entity_id"], paper_id=pid, claim_type=rel.get("claim_type", "agent_inference"), evidence_ids=rel.get("evidence_ids") or [], note=rel.get("note"))
        else:
            gap = kb.add_entity("ResearchGap", f"{pid}: unresolved relation endpoint {rel.get('src')} -> {rel.get('rel')} -> {rel.get('dst')}", paper_id=pid, claim_type="agent_inference", data={"relation_config": rel})
            kb.add_relation(gap["entity_id"], "DERIVED_FROM", pid_ent, paper_id=pid, claim_type="agent_inference")
    for res in (cfg.get("comparison") or {}).get("original_results") or []:
        label = res.get("label") or res.get("id")
        if not label:
            continue
        ent = kb.add_entity("Result", f"{pid}: {label}", paper_id=pid, claim_type="original_paper", evidence_ids=res.get("evidence_ids") or [], entity_id=f"result:{pid}:{res.get('id')}", data={"value": res.get("value"), "unit": res.get("unit"), "period": res.get("period"), "table_number": res.get("table_number"), "page_number": res.get("page_number")})
        kb.add_relation(ent["entity_id"], "DERIVED_FROM", pid_ent, paper_id=pid, claim_type="original_paper")
    for claim in cfg.get("contradictions") or []:
        # contradictions/support against prior research (structured, citation-backed)
        dst = kb.find(str(claim.get("against")), entity_type=claim.get("against_type") or "Paper")
        if dst is None:
            dst = kb.add_entity(str(claim.get("against_type") or "ResearchQuestion"), str(claim.get("against")), claim_type="original_paper")
        src = kb.find(str(claim.get("claim")), entity_type=claim.get("claim_type_entity") or "Result")
        if src is None:
            src = kb.add_entity(claim.get("claim_type_entity") or "Result", str(claim.get("claim")), paper_id=pid, claim_type=claim.get("claim_type", "quantlab_local"), evidence_ids=claim.get("evidence_ids") or [])
        kb.add_relation(src["entity_id"], str(claim.get("rel", "CONTRADICTS")), dst["entity_id"], paper_id=pid, claim_type=claim.get("claim_type", "quantlab_local"), evidence_ids=claim.get("evidence_ids") or [], note=claim.get("note"))


__all__ = ["CLAIM_TYPES", "ENTITY_TYPES", "KnowledgeBase", "RELATIONS", "populate_from_registry"]
