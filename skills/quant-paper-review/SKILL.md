---
name: quant-paper-review
description: Independent Paper/Quant/Engineering review of a paper study and platform, and frozen-code blind replication test. Use as a separate-context reviewer to verify sources, formulas, citations, data/lookahead/accounting, generic-engine reuse, and to record verdicts honestly.
---
> Docs: `docs/PHASE5_REVIEW.md`, `docs/BLIND_REPLICATION.md`, `RESEARCH_DISCIPLINE.md`.

## Review dimensions
**(A) Paper review**: real legal sources/versions/hashes; formula accuracy vs rendered pages; page/equation/table/quote evidence alignment; numerical match to original claims; no fabricated conditions/results; abstract-only never formal replication; cross-market classification correct; proxy/data gaps declared.
**(B) Quant review**: data mapping and units; no look-ahead (truncation tests); sample splits; holding/rebalance/skip; overlapping portfolio math; neutralization scope (effective universe); long-short vs long-only accounting; costs/turnover; Fama-MacBeth/HAC validity; multiple testing; statistical significance vs economic significance; exploratory vs prospective labelling.
**(C) Engineering review**: no paper-specific hardcoding (`grep` for paper ids/titles in `src/quantlab`); generic engine & operator reuse; cache keys/lineage correctness; artifact completeness/lineage verify; configs actually control computation; reproducible report bytes; tests offline synthetic only.

## Blind test protocol
1. Record `uv run python scripts/phase5_source_hash.py --json` before.
2. Independent agent picks a 5th unseen paper with legal full public text and suitable existing data; executes ONLY standard Skills/CLI/Spec V2 (no src/scripts/skills/configs edits except paper metadata/evidence/research config/artifacts).
3. Record source hash after (must equal); all errors/capability gaps recorded honestly. If gap → repair → re-freeze → brand-new unseen paper (never reuse known question).
4. Write report `docs/BLIND_REPLICATION.md` and `artifacts/papers/reviews/<pid>.json`; `paper report` includes review section.
5. Never package failure as success; verdicts ACCEPT / ACCEPT WITH FIXES / REJECT with itemized findings.
