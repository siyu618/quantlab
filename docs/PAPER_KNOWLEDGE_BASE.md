# Paper Knowledge Base (Phase 5 KB)

**Code**: `src/quantlab/papers/knowledge.py` — local SQLite `<artifacts_dir>/papers/knowledge.sqlite`, no vector DB.
**CLI**: `quantlab knowledge rebuild|search|show|related|factors|contradictions|gaps|stats`.

## Entities and relations
Entities: `Paper, Author, ResearchQuestion, Hypothesis, Equation, Factor, Dataset, Methodology, Experiment, Result, Evidence, Limitation, Replication, ResearchGap`.
Relations: `CITES, EXTENDS, CONTRADICTS, SUPPORTS, REPLICATES, USES_FACTOR, USES_DATASET, DERIVED_FROM, SUPERSEDES, RELATED_TO`.
Every entity and relation carries `claim_type` ∈ {`original_paper`, `quantlab_local`, `agent_inference`, `unverified_hypothesis`} and `evidence_ids` where applicable. Contradiction/support relations only exist from explicit, evidence-linked claims (configured in paper study config or derived comparisons); no automatic semantic inference.

## Population
`knowledge rebuild --config-dir configs/papers` rebuilds from: registry papers/authors/evidence; understanding fields (question/rationale/hypotheses/`paper_limitations` → Limitation entities); replication plan (Replication entity with classification/dimensions, ResearchGap entities per data gap). Cross-market/conceptual plans link Replication to Paper via `RELATED_TO` (never `REPLICATES`, which is reserved for EXACT/CLOSE replication); study configs contribute Equation/Factor/Dataset/Result entities, configured relations/contradictions, and any unresolved configured relation endpoint is recorded as an explicit ResearchGap (never silently dropped).

## Query patterns
- papers on momentum / illiquidity: `knowledge search --query momentum`; `knowledge factors`.
- which factors fail in A-shares / contradict prior research: `knowledge contradictions` (SUPPORTS/CONTRADICTS) + per-paper report `comparisons` and `original_paper` vs `quantlab_local` claims.
- replication data gaps: `knowledge gaps`; repeated factors / similar exposures: `knowledge factors` + `paper cross-compare` correlation clusters.
- Every answer must cite evidence ids / artifact paths and state claim type; if the KB lacks evidence say so.

## Example queries
```bash
uv run quantlab knowledge rebuild --config-dir configs/papers --json
uv run quantlab knowledge search --query "momentum" --json
uv run quantlab knowledge show --entity paper:jegadeesh_titman_1993 --json
uv run quantlab knowledge related --entity jegadeesh_titman_1993 --rel USES_FACTOR --json
uv run quantlab knowledge factors --json
uv run quantlab knowledge contradictions --json
uv run quantlab knowledge gaps --json
```
