"""Local SQLite paper registry with dedupe, versions and evidence provenance.

Location: ``<artifacts_dir>/papers/registry.sqlite``; local PDF copies under
``<artifacts_dir>/papers/files/<sha256>.pdf`` (git-ignored artifacts dir).
Network metadata lookup (Crossref / OpenAlex) happens only on explicit request
via the CLI ``--fetch-metadata`` option; importing from local metadata/file is
fully offline and idempotent.
"""

from __future__ import annotations

import datetime as dt
import difflib
import hashlib
import json
import re
import sqlite3
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from quantlab.papers import papers_root

VALID_EXTRACTION = ("NO_FILE", "NOT_EXTRACTED", "PARTIAL", "EXTRACTED", "SCANNED_NEEDS_OCR", "FAILED")
VALID_REPLICATION = (
    "NOT_STARTED", "ACCESS_BLOCKED", "PLANNED", "IN_PROGRESS", "COMPLETED",
    "COMPLETED_CROSS_MARKET", "CONCEPTUAL_ONLY", "NOT_FEASIBLE", "FAILED",
)
VALID_VERSIONS = ("published", "working_paper", "working_paper_preprint", "preprint", "replication", "other")


def _now() -> str:
    return dt.datetime.now(dt.UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _norm_doi(doi: str | None) -> str | None:
    if not doi:
        return None
    s = str(doi).strip().lower()
    s = re.sub(r"^https?://(dx\.)?doi\.org/", "", s)
    s = re.sub(r"^doi:\s*", "", s)
    return s or None


def _norm_title(title: str | None) -> str:
    if not title:
        return ""
    s = re.sub(r"[^a-z0-9]+", " ", str(title).lower())
    return re.sub(r"\s+", " ", s).strip()


def _title_similarity(a: str, b: str) -> float:
    na, nb = _norm_title(a), _norm_title(b)
    if not na or not nb:
        return 0.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def _slug(text: str, max_len: int = 48) -> str:
    s = re.sub(r"[^a-z0-9]+", "_", str(text).lower()).strip("_")
    return s[:max_len].strip("_") or "paper"


def _sha256_bytes(b: bytes) -> str:
    return hashlib.sha256(b).hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class PaperRegistry:
    def __init__(self, settings_or_store: Any):
        self.root = papers_root(settings_or_store)
        self.db_path = self.root / "registry.sqlite"
        self.files_dir = self.root / "files"
        self.files_dir.mkdir(parents=True, exist_ok=True)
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
            CREATE TABLE IF NOT EXISTS papers (
              paper_id TEXT PRIMARY KEY,
              title TEXT NOT NULL,
              authors_json TEXT,
              publication_year INTEGER,
              journal TEXT,
              doi TEXT,
              arxiv_id TEXT,
              ssrn_id TEXT,
              source_url TEXT,
              publication_version TEXT,
              abstract TEXT,
              keywords_json TEXT,
              research_topics_json TEXT,
              asset_class TEXT,
              market TEXT,
              sample_period TEXT,
              data_sources_json TEXT,
              citation_metadata_json TEXT,
              license TEXT,
              local_file TEXT,
              content_hash TEXT,
              imported_at TEXT,
              extraction_status TEXT DEFAULT 'NO_FILE',
              replication_status TEXT DEFAULT 'NOT_STARTED',
              metadata_json TEXT
            );
            CREATE TABLE IF NOT EXISTS paper_versions (
              version_id TEXT PRIMARY KEY,
              paper_id TEXT NOT NULL,
              label TEXT,
              doi TEXT,
              arxiv_id TEXT,
              ssrn_id TEXT,
              source_url TEXT,
              publication_version TEXT,
              local_file TEXT,
              content_hash TEXT,
              imported_at TEXT,
              notes TEXT
            );
            CREATE TABLE IF NOT EXISTS evidence (
              evidence_id TEXT PRIMARY KEY,
              paper_id TEXT NOT NULL,
              document_version TEXT,
              evidence_type TEXT,
              page_number INTEGER,
              section TEXT,
              equation_number TEXT,
              table_number TEXT,
              bbox_json TEXT,
              source_text TEXT,
              source_hash TEXT,
              extraction_method TEXT,
              confidence TEXT,
              verification_status TEXT,
              note TEXT,
              created_at TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_papers_doi ON papers(doi);
            CREATE INDEX IF NOT EXISTS idx_papers_hash ON papers(content_hash);
            CREATE INDEX IF NOT EXISTS idx_versions_paper ON paper_versions(paper_id);
            CREATE INDEX IF NOT EXISTS idx_evidence_paper ON evidence(paper_id);
            """
        )
        con.commit()
        con.close()

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _row(row: sqlite3.Row | None) -> dict[str, Any] | None:
        if row is None:
            return None
        d = dict(row)
        for k in ("authors_json", "keywords_json", "research_topics_json", "data_sources_json", "citation_metadata_json", "metadata_json"):
            if k in d and d[k] is not None:
                out_k = k.replace("_json", "")
                try:
                    d[out_k] = json.loads(d[k])
                except Exception:  # noqa: BLE001
                    d[out_k] = d[k]
        d.pop("authors_json", None)
        return d

    def list_papers(self) -> list[dict[str, Any]]:
        con = self._connect()
        rows = con.execute("SELECT * FROM papers ORDER BY paper_id").fetchall()
        con.close()
        return [self._row(r) for r in rows if r is not None]  # type: ignore[misc]

    def get_paper(self, paper_id: str) -> dict[str, Any] | None:
        con = self._connect()
        row = con.execute("SELECT * FROM papers WHERE paper_id = ?", (paper_id,)).fetchone()
        con.close()
        return self._row(row)

    def find_by_doi(self, doi: str | None) -> dict[str, Any] | None:
        nd = _norm_doi(doi)
        if not nd:
            return None
        con = self._connect()
        rows = con.execute("SELECT * FROM papers").fetchall()
        con.close()
        for r in rows:
            if _norm_doi(r["doi"]) == nd:
                return self._row(r)
        return None

    def find_by_hash(self, content_hash: str | None) -> dict[str, Any] | None:
        if not content_hash:
            return None
        con = self._connect()
        row = con.execute("SELECT * FROM papers WHERE content_hash = ?", (content_hash,)).fetchone()
        con.close()
        return self._row(row)

    def find_by_title(self, title: str | None, *, threshold: float = 0.92) -> tuple[dict[str, Any] | None, float]:
        if not title:
            return None, 0.0
        best, best_sim = None, 0.0
        for p in self.list_papers():
            sim = _title_similarity(title, p.get("title") or "")
            if sim > best_sim:
                best, best_sim = p, sim
        if best is not None and best_sim >= threshold:
            return best, best_sim
        return None, best_sim

    def local_path(self, paper: dict[str, Any]) -> Path | None:
        lf = paper.get("local_file")
        if not lf:
            return None
        p = Path(lf)
        if not p.is_absolute():
            p = self.root / lf
        return p

    def _store_file(self, source: Path) -> tuple[str, str]:
        raw = source.read_bytes()
        h = _sha256_bytes(raw)
        dest = self.files_dir / f"{h}{source.suffix.lower() or '.pdf'}"
        if not dest.exists():
            tmp = dest.with_suffix(dest.suffix + ".tmp")
            tmp.write_bytes(raw)
            tmp.replace(dest)
        return f"files/{dest.name}", h

    def _unique_paper_id(self, base: str, *, exclude: str | None = None) -> str:
        existing = {p["paper_id"] for p in self.list_papers() if p["paper_id"] != exclude}
        if base not in existing:
            return base
        i = 2
        while f"{base}_{i}" in existing:
            i += 1
        return f"{base}_{i}"

    # ------------------------------------------------------------- import
    def import_paper(
        self,
        *,
        file_path: str | Path | None = None,
        paper_id: str | None = None,
        title: str | None = None,
        authors: list[str] | None = None,
        publication_year: int | None = None,
        journal: str | None = None,
        doi: str | None = None,
        arxiv_id: str | None = None,
        ssrn_id: str | None = None,
        source_url: str | None = None,
        publication_version: str | None = None,
        abstract: str | None = None,
        keywords: list[str] | None = None,
        research_topics: list[str] | None = None,
        asset_class: str | None = None,
        market: str | None = None,
        sample_period: str | None = None,
        data_sources: list[str] | None = None,
        citation_metadata: dict[str, Any] | None = None,
        license: str | None = None,
        fetch_metadata: str | None = None,
        notes: str | None = None,
    ) -> dict[str, Any]:
        """Import a paper (file and/or metadata); idempotent + dedupe.

        Dedupe order: DOI match -> file content hash match -> title similarity
        (>=0.92). A duplicate returns ``{"duplicate": True, "paper_id": ...}``
        and records a new version row only when the file hash differs.
        """
        if publication_version and publication_version not in VALID_VERSIONS:
            raise ValueError(f"publication_version must be one of {VALID_VERSIONS}")
        if fetch_metadata:
            meta = fetch_metadata_for(doi=doi, arxiv_id=arxiv_id, title=title, source=fetch_metadata, arxiv_id_or_url=source_url)
            title = title or meta.get("title")
            authors = authors or meta.get("authors")
            publication_year = publication_year or meta.get("publication_year")
            journal = journal or meta.get("journal")
            doi = doi or meta.get("doi")
            abstract = abstract or meta.get("abstract")
            citation_metadata = {**(meta.get("citation_metadata") or {}), **(citation_metadata or {})}
            source_url = source_url or meta.get("source_url")
        content_hash = None
        rel_file = None
        src_path = Path(file_path) if file_path else None
        if src_path is not None:
            if not src_path.exists():
                raise FileNotFoundError(f"paper file not found: {src_path}")
            if not title:
                title = src_path.stem.replace("_", " ")
            content_hash = _sha256_file(src_path)

        # dedupe
        existing = None
        reason = None
        if doi:
            existing = self.find_by_doi(doi)
            reason = "doi" if existing else None
        if existing is None and content_hash:
            existing = self.find_by_hash(content_hash)
            reason = "content_hash" if existing else None
        sim = 0.0
        if existing is None and title:
            cand, sim = self.find_by_title(title)
            if cand is not None:
                existing = cand
                reason = "title_similarity"
        if existing is not None:
            if content_hash and content_hash != existing.get("content_hash"):
                # revised version / new file for the same work: link version
                vid = _sha256_bytes(f"{existing['paper_id']}|{content_hash}".encode())[:16]
                self.add_version(
                    paper_id=existing["paper_id"], version_id=vid,
                    label=publication_version or "other",
                    doi=doi or existing.get("doi"), arxiv_id=arxiv_id or existing.get("arxiv_id"),
                    ssrn_id=ssrn_id or existing.get("ssrn_id"), source_url=source_url or existing.get("source_url"),
                    publication_version=publication_version or "other",
                    file_path=src_path, notes=notes,
                )
            return {"duplicate": True, "dedupe_reason": reason, "title_similarity": round(sim, 4), "paper_id": existing["paper_id"], "created": False, "version_added": bool(content_hash and content_hash != existing.get("content_hash")), "paper": self.get_paper(existing["paper_id"])}

        if src_path is not None:
            rel_file, content_hash = self._store_file(src_path)
        if not title:
            if doi:
                title = f"Untitled ({doi})"
            elif arxiv_id:
                title = f"Untitled (arXiv:{arxiv_id})"
            else:
                raise ValueError("title is required when no file metadata/fetch is provided")
        base_id = _slug(paper_id) if paper_id else _slug(f"{str((authors or ['paper'])[0]).split()[-1]}_{publication_year or 'nd'}_{_slug((title or '').split()[0] if title else 'paper', 24)}")
        if paper_id:
            pid = paper_id if self.get_paper(paper_id) is None else self._unique_paper_id(base_id)
        else:
            pid = self._unique_paper_id(base_id)
        now = _now()
        extraction_status = "NOT_EXTRACTED" if rel_file else "NO_FILE"
        replication_status = "ACCESS_BLOCKED" if (not rel_file) else "NOT_STARTED"
        meta_json = {"import_notes": notes, "metadata_sources": [fetch_metadata] if fetch_metadata else ["manual"]}
        con = self._connect()
        con.execute(
            """INSERT INTO papers(paper_id,title,authors_json,publication_year,journal,doi,arxiv_id,ssrn_id,
               source_url,publication_version,abstract,keywords_json,research_topics_json,asset_class,market,
               sample_period,data_sources_json,citation_metadata_json,license,local_file,content_hash,imported_at,
               extraction_status,replication_status,metadata_json)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                pid, title, json.dumps(authors or []), publication_year, journal, _norm_doi(doi), arxiv_id, ssrn_id,
                source_url, publication_version or "published", abstract, json.dumps(keywords or []),
                json.dumps(research_topics or []), asset_class, market, sample_period, json.dumps(data_sources or []),
                json.dumps(citation_metadata or {}), license, rel_file, content_hash, now,
                extraction_status, replication_status, json.dumps(meta_json),
            ),
        )
        vid = _sha256_bytes(f"{pid}|{content_hash or 'nofile'}".encode())[:16]
        con.execute(
            """INSERT OR IGNORE INTO paper_versions(version_id,paper_id,label,doi,arxiv_id,ssrn_id,source_url,
               publication_version,local_file,content_hash,imported_at,notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (vid, pid, publication_version or "published", _norm_doi(doi), arxiv_id, ssrn_id, source_url,
             publication_version or "published", rel_file, content_hash, now, notes),
        )
        con.commit()
        con.close()
        return {"duplicate": False, "paper_id": pid, "created": True, "dedupe_reason": None, "version_id": vid, "extraction_status": extraction_status, "replication_status": replication_status, "paper": self.get_paper(pid)}

    def add_version(
        self, *, paper_id: str, label: str | None = None, doi: str | None = None,
        arxiv_id: str | None = None, ssrn_id: str | None = None, source_url: str | None = None,
        publication_version: str | None = None, file_path: str | Path | None = None,
        version_id: str | None = None, notes: str | None = None,
    ) -> dict[str, Any]:
        if self.get_paper(paper_id) is None:
            raise KeyError(f"unknown paper {paper_id}")
        rel_file, content_hash = (None, None)
        if file_path:
            rel_file, content_hash = self._store_file(Path(file_path))
        vid = version_id or _sha256_bytes(f"{paper_id}|{content_hash or ''}|{label or ''}|{publication_version or ''}".encode())[:16]
        con = self._connect()
        con.execute(
            """INSERT OR REPLACE INTO paper_versions(version_id,paper_id,label,doi,arxiv_id,ssrn_id,source_url,
               publication_version,local_file,content_hash,imported_at,notes) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (vid, paper_id, label, _norm_doi(doi), arxiv_id, ssrn_id, source_url, publication_version or label or "other",
             rel_file, content_hash, _now(), notes),
        )
        con.commit()
        con.close()
        return {"version_id": vid, "paper_id": paper_id, "local_file": rel_file, "content_hash": content_hash}

    def list_versions(self, paper_id: str) -> list[dict[str, Any]]:
        con = self._connect()
        rows = con.execute("SELECT * FROM paper_versions WHERE paper_id = ? ORDER BY imported_at, version_id", (paper_id,)).fetchall()
        con.close()
        return [dict(r) for r in rows]

    def update_status(self, paper_id: str, *, extraction_status: str | None = None, replication_status: str | None = None) -> dict[str, Any]:
        if extraction_status is not None and extraction_status not in VALID_EXTRACTION:
            raise ValueError(f"extraction_status must be one of {VALID_EXTRACTION}")
        if replication_status is not None and replication_status not in VALID_REPLICATION:
            raise ValueError(f"replication_status must be one of {VALID_REPLICATION}")
        con = self._connect()
        cur = con.execute("SELECT * FROM papers WHERE paper_id = ?", (paper_id,)).fetchone()
        if cur is None:
            con.close()
            raise KeyError(f"unknown paper {paper_id}")
        es = extraction_status if extraction_status is not None else cur["extraction_status"]
        rs = replication_status if replication_status is not None else cur["replication_status"]
        con.execute("UPDATE papers SET extraction_status=?, replication_status=? WHERE paper_id=?", (es, rs, paper_id))
        con.commit()
        con.close()
        return self.get_paper(paper_id) or {}

    def update_fields(self, paper_id: str, **fields: Any) -> dict[str, Any]:
        allowed = {
            "title", "publication_year", "journal", "doi", "arxiv_id", "ssrn_id", "source_url",
            "publication_version", "abstract", "asset_class", "market", "sample_period", "license",
            "local_file", "content_hash", "extraction_status", "replication_status",
        }
        json_fields = {"authors": "authors_json", "keywords": "keywords_json", "research_topics": "research_topics_json",
                       "data_sources": "data_sources_json", "citation_metadata": "citation_metadata_json"}
        sets, vals = [], []
        for k, v in fields.items():
            if v is None:
                continue
            if k in json_fields:
                sets.append(f"{json_fields[k]}=?")
                vals.append(json.dumps(v))
            elif k in allowed:
                sets.append(f"{k}=?")
                vals.append(_norm_doi(v) if k == "doi" else v)
        if sets:
            con = self._connect()
            con.execute(f"UPDATE papers SET {', '.join(sets)} WHERE paper_id=?", (*vals, paper_id))
            con.commit()
            con.close()
        return self.get_paper(paper_id) or {}

    def search(self, query: str) -> list[dict[str, Any]]:
        q = _norm_title(query)
        if not q:
            return self.list_papers()
        terms = q.split()
        out = []
        for p in self.list_papers():
            blob = _norm_title(" ".join(str(p.get(k) or "") for k in ("title", "abstract", "journal", "keywords", "research_topics", "authors")))
            if all(t in blob for t in terms):
                out.append(p)
        return out

    # ------------------------------------------------------------- evidence
    def add_evidence(self, paper_id: str, evidence: dict[str, Any]) -> dict[str, Any]:
        if self.get_paper(paper_id) is None:
            raise KeyError(f"unknown paper {paper_id}")
        src_text = str(evidence.get("source_text") or "")
        if not src_text.strip():
            raise ValueError("evidence requires non-empty source_text (quote/transcription)")
        source_hash = evidence.get("source_hash") or _sha256_bytes(src_text.encode("utf-8"))[:16]
        rec = {
            "paper_id": paper_id,
            "document_version": evidence.get("document_version") or "published",
            "evidence_type": evidence.get("evidence_type") or "text",
            "page_number": int(evidence["page_number"]) if evidence.get("page_number") is not None else None,
            "section": evidence.get("section"),
            "equation_number": str(evidence["equation_number"]) if evidence.get("equation_number") is not None else None,
            "table_number": str(evidence["table_number"]) if evidence.get("table_number") is not None else None,
            "bbox_json": json.dumps(evidence.get("bbox")) if evidence.get("bbox") is not None else None,
            "source_text": src_text,
            "source_hash": source_hash,
            "extraction_method": evidence.get("extraction_method") or "manual",
            "confidence": str(evidence.get("confidence") or "medium"),
            "verification_status": str(evidence.get("verification_status") or "UNVERIFIED"),
            "note": evidence.get("note"),
        }
        # deterministic id: same paper/version/page/quote -> same evidence id (idempotent)
        eid = evidence.get("evidence_id") or _sha256_bytes(
            f"{paper_id}|{rec['document_version']}|{rec['evidence_type']}|{rec['page_number']}|{rec['equation_number']}|{rec['table_number']}|{source_hash}".encode()
        )[:16]
        con = self._connect()
        con.execute(
            """INSERT OR REPLACE INTO evidence(evidence_id,paper_id,document_version,evidence_type,page_number,
               section,equation_number,table_number,bbox_json,source_text,source_hash,extraction_method,confidence,
               verification_status,note,created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (eid, rec["paper_id"], rec["document_version"], rec["evidence_type"], rec["page_number"], rec["section"],
             rec["equation_number"], rec["table_number"], rec["bbox_json"], rec["source_text"], rec["source_hash"],
             rec["extraction_method"], rec["confidence"], rec["verification_status"], rec["note"], _now()),
        )
        con.commit()
        con.close()
        out = self.get_evidence(eid)
        assert out is not None
        return out

    @staticmethod
    def _ev_row(row: sqlite3.Row) -> dict[str, Any]:
        d = dict(row)
        if d.get("bbox_json") is not None:
            try:
                d["bbox"] = json.loads(d["bbox_json"])
            except Exception:  # noqa: BLE001
                d["bbox"] = None
        d.pop("bbox_json", None)
        return d

    def get_evidence(self, evidence_id: str) -> dict[str, Any] | None:
        con = self._connect()
        row = con.execute("SELECT * FROM evidence WHERE evidence_id = ?", (evidence_id,)).fetchone()
        con.close()
        return self._ev_row(row) if row is not None else None

    def list_evidence(self, paper_id: str | None = None, *, evidence_type: str | None = None) -> list[dict[str, Any]]:
        con = self._connect()
        if paper_id and evidence_type:
            rows = con.execute("SELECT * FROM evidence WHERE paper_id=? AND evidence_type=? ORDER BY evidence_id", (paper_id, evidence_type)).fetchall()
        elif paper_id:
            rows = con.execute("SELECT * FROM evidence WHERE paper_id=? ORDER BY page_number, evidence_id", (paper_id,)).fetchall()
        elif evidence_type:
            rows = con.execute("SELECT * FROM evidence WHERE evidence_type=? ORDER BY paper_id, evidence_id", (evidence_type,)).fetchall()
        else:
            rows = con.execute("SELECT * FROM evidence ORDER BY paper_id, page_number, evidence_id").fetchall()
        con.close()
        return [self._ev_row(r) for r in rows]

    def inspect(self, paper_id: str) -> dict[str, Any]:
        p = self.get_paper(paper_id)
        if p is None:
            raise KeyError(f"unknown paper {paper_id}")
        lp = self.local_path(p)
        info: dict[str, Any] = {
            "paper": p,
            "local_file_exists": bool(lp and lp.exists()),
            "local_file_size_bytes": lp.stat().st_size if lp and lp.exists() else None,
            "versions": self.list_versions(paper_id),
            "n_evidence": len(self.list_evidence(paper_id)),
            "evidence_by_type": {},
            "extracted_artifacts": [],
        }
        for ev in self.list_evidence(paper_id):
            t = ev.get("evidence_type") or "text"
            info["evidence_by_type"][t] = info["evidence_by_type"].get(t, 0) + 1
        ext_dir = self.root / "extracted" / paper_id
        if ext_dir.exists():
            info["extracted_artifacts"] = sorted(str(p2.relative_to(ext_dir)) for p2 in ext_dir.rglob("*") if p2.is_file())
        return info

    def status_summary(self) -> dict[str, Any]:
        papers = self.list_papers()
        out = {
            "n_papers": len(papers),
            "n_with_local_file": sum(1 for p in papers if p.get("local_file")),
            "by_extraction_status": {},
            "by_replication_status": {},
            "papers": [
                {
                    "paper_id": p["paper_id"], "title": p.get("title"), "year": p.get("publication_year"),
                    "doi": p.get("doi"), "has_file": bool(p.get("local_file")),
                    "extraction_status": p.get("extraction_status"),
                    "replication_status": p.get("replication_status"),
                }
                for p in papers
            ],
        }
        for p in papers:
            es = p.get("extraction_status") or "UNKNOWN"
            rs = p.get("replication_status") or "UNKNOWN"
            out["by_extraction_status"][es] = out["by_extraction_status"].get(es, 0) + 1
            out["by_replication_status"][rs] = out["by_replication_status"].get(rs, 0) + 1
        return out


# ----------------------------------------------------------- metadata fetch
def _http_json(url: str, timeout: int = 25) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "quantlab-paper-registry/1.0 (local research; metadata only)"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def fetch_metadata_for(*, doi: str | None = None, arxiv_id: str | None = None, title: str | None = None, source: str = "crossref", arxiv_id_or_url: str | None = None) -> dict[str, Any]:
    """Explicit network metadata lookup (Crossref / OpenAlex); no full-text download."""
    src = source.lower()
    if src == "crossref" and doi:
        data = _http_json("https://api.crossref.org/works/" + urllib.parse.quote(_norm_doi(doi) or doi))
        m = (data or {}).get("message") or {}
        authors = [f"{a.get('given','')} {a.get('family','')}".strip() for a in (m.get("author") or [])]
        year = None
        for key in ("published-print", "published-online", "issued", "created"):
            parts = ((m.get(key) or {}).get("date-parts") or [[None]])[0]
            if parts and parts[0]:
                year = int(parts[0])
                break
        return {
            "title": (m.get("title") or [None])[0],
            "authors": authors,
            "publication_year": year,
            "journal": (m.get("container-title") or [None])[0],
            "doi": _norm_doi(m.get("DOI")) or _norm_doi(doi),
            "abstract": re.sub(r"<[^>]+>", " ", m.get("abstract") or "").strip() or None,
            "source_url": m.get("URL"),
            "citation_metadata": {"crossref": {"publisher": m.get("publisher"), "volume": m.get("volume"), "issue": m.get("issue"), "page": m.get("page"), "type": m.get("type")}},
        }
    if src in ("openalex", "crossref") and (doi or title or arxiv_id):
        if doi:
            url = "https://api.openalex.org/works/https://doi.org/" + urllib.parse.quote(_norm_doi(doi) or doi)
        else:
            q = title or arxiv_id or ""
            url = "https://api.openalex.org/works?search=" + urllib.parse.quote(q) + "&per-page=1&mailto=research@example.org"
        data = _http_json(url)
        w = data if "id" in data and "title" in data else ((data.get("results") or [{}])[0])
        authors = [a.get("author", {}).get("display_name") for a in (w.get("authorships") or []) if a.get("author")]
        return {
            "title": w.get("display_name") or w.get("title"),
            "authors": [a for a in authors if a],
            "publication_year": w.get("publication_year"),
            "journal": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
            "doi": _norm_doi(w.get("doi")),
            "abstract": None,
            "source_url": w.get("doi") or (w.get("id") or "").replace("https://openalex.org/", "https://openalex.org/works/"),
            "citation_metadata": {"openalex": {"id": w.get("id"), "cited_by_count": w.get("cited_by_count"), "open_access": w.get("open_access"), "license": w.get("license")}},
        }
    raise ValueError("fetch_metadata requires doi (crossref) or doi/title/arxiv_id (openalex)")


__all__ = ["PaperRegistry", "VALID_EXTRACTION", "VALID_REPLICATION", "fetch_metadata_for"]
