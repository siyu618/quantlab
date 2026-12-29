# Paper Registry (Phase 5.1)

**Location**: local SQLite `<QUANTLAB_ARTIFACTS_DIR>/papers/registry.sqlite`; local PDF copies under `papers/files/<sha256>.pdf` (artifacts dir, git-ignored — never commit copyrighted full texts, DBs or caches).
**Code**: `src/quantlab/papers/registry.py`. **CLI**: `quantlab paper import|list|show|search|inspect|versions|status`.

## Metadata fields
`paper_id`, `title`, `authors`, `publication_year`, `journal`, `doi`, `arxiv_id`, `ssrn_id`, `source_url`, `publication_version`, `abstract`, `keywords`, `research_topics`, `asset_class`, `market`, `sample_period`, `data_sources`, `citation_metadata`, `license`, `local_file`, `content_hash`, `imported_at`, `extraction_status`, `replication_status`.

Statuses:
- `extraction_status`: `NO_FILE` → `NOT_EXTRACTED` → `PARTIAL` / `EXTRACTED` / `SCANNED_NEEDS_OCR` / `FAILED`.
- `replication_status`: `NOT_STARTED`, `ACCESS_BLOCKED`, `PLANNED`, `IN_PROGRESS`, `COMPLETED`, `COMPLETED_CROSS_MARKET`, `CONCEPTUAL_ONLY`, `NOT_FEASIBLE`, `FAILED`.

## Import, versions, dedupe
- Inputs: local PDF (`--file`), DOI/arXiv/SSRN/public URL/manual metadata; `--fetch-metadata crossref|openalex` performs explicit metadata-only network lookup (never downloads full text).
- Dedupe order: DOI (normalized) → file content hash → title similarity ≥ 0.92 (difflib on normalized title). Duplicates return `{duplicate: true, dedupe_reason, paper_id}` and never overwrite.
- Idempotent: re-importing identical metadata/file leaves the record unchanged. Same work with a different PDF links a `paper_versions` row (working paper / published / revision labels), accessible via `paper versions`.
- Access honesty: legal public sources only (author/university repositories, open journal pages, publisher/licensed local copies); no paywall/login bypass; missing full text is recorded as `NO_FILE` / `ACCESS_BLOCKED` and is never treated as a formal replication source.

## Evidence records
Table `evidence`: `evidence_id` (deterministic hash of paper/version/type/page/equation/table/source hash — idempotent), `paper_id`, `document_version`, `evidence_type`, `page_number`, `section`, `equation_number`, `table_number`, `bbox`, `source_text` (short quote/transcription), `source_hash`, `extraction_method`, `confidence`, `verification_status`, `note`, `created_at`.
- Add via `paper add-evidence` or `paper evidence-import --file configs/papers/evidence/<pid>.json`.
- Curated evidence batches are stored in `configs/papers/evidence/*.json` (short quotes + page/equation/table pointers only; not full text). Re-importing every batch with `paper evidence-import` deterministically reconstructs the registry evidence ID set (IDs are content-addressed; 14/14/12/14 records for JT1993/Amihud2019/Ang/1990 respectively).

## Observed registry (Phase 5 first batch 2026-12-28 + independent blind test 2026-12-29)
| paper_id | full text | source / version | evidence |
|---|---|---|---|
| `jegadeesh_titman_1993` | yes (28-page PDF, university-hosted JSTOR scan; local only) | University of Houston Bauer course page; published JF 1993 48(1):65-91 | 14 records |
| `ang_hodrick_xing_zhang_2006` | yes (43-page 13 Aug 2003 working paper) | Rice University co-author page; published JF 2006 61(1):259-299 | 14 records (all `working_paper_preprint`; includes Table 10 sign-convention footnote p.40) |
| `amihud_2002` | **no — ACCESS_BLOCKED** | NYU Faculty Digital Archive `FIN-00-041.pdf` returned HTTP 503 maintenance on 2026-12-28; Elsevier paywalled; metadata from Crossref/OpenAlex only | 0 (no original quotes) |
| `amihud_2019_revisit` | yes (19-page open journal PDF) | Critical Finance Review 8:203-221 legal open PDF; separate follow-up paper by Amihud explaining/extending 2002 (used as secondary source for ILLIQ; not the 2002 original) | 12 records |
| `jegadeesh_1990` | yes (19-page scanned PDF; no text layer) | Public academic finance archive; scanned published JF 1990 45(3):881-898; read via rendered pages + agent vision | 14 records (agent_vision verbatim-normalized transcriptions; page numbers corrected to local PDF pages = article page − 879) |
| `bali_cakici_whitelaw_2011` (blind test 5th) | yes (49-page author-hosted accepted manuscript, Feb 2010) | NYU Stern co-author page (`max jfe.pdf`), JFE 2011 99(2):427-446, DOI 10.1016/j.jfineco.2010.08.014; local copy SHA-256 `16e618adfbe316da3653225b1a885584269c6eed94dbe6a3908720f0570d5658` | 36 records (28 pdfplumber + 8 agent_vision; `working_paper_preprint`, all VERIFIED) |

Commands:
```bash
uv run quantlab paper import --file <pdf> --paper-id <id> --title ... --doi ... --source-url ... --license ... --json
uv run quantlab paper list --json ; paper show --paper-id ID ; paper search --query "momentum" ; paper inspect --paper-id ID ; paper versions --paper-id ID ; paper status
```
