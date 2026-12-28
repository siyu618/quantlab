# Paper Reader (Phase 5.2)

**Code**: `src/quantlab/papers/reader.py` (pdfplumber text/tables + pypdf fallback; pypdfium2 page render). **CLI**: `paper extract|sections|read|tables|equations|references|render|evidence`.

## Extraction outputs (`artifacts/papers/extracted/<paper_id>/`)
- `meta.json`: per page (`page_number`, `width/height`, `text`, `text_preview`, `source_hash`, `n_chars`, `n_lines`, line bboxes, `two_column_suspected`, `scanned_candidate`), detected sections, table records, equation candidates, figure regions, references, quality summary.
- `text.txt`, `tables.json`, `equations.json`, `references.json`, `quality.json`.
- Quality checks: scanned-PDF detection (text < 80 chars/page), low-text pages, two-column suspicion (line clustering left/right halves), text coverage, untrusted instruction flags.
- `extraction_status`: `EXTRACTED`, `PARTIAL`, `SCANNED_NEEDS_OCR`, `FAILED`.
- Heuristic section detection (Abstract, Introduction, Related work, Data, Methodology, Results, Robustness, Conclusion, References, Appendix) with page/char offsets and source hashes; fallback `body`.
- Tables: pdfplumber ruled extraction → text strategy → caption-anchored line-block heuristic; each table records table_id, page, table_number candidate, rows, source_hash, method and confidence (`low` for heuristic).
- Equation localization: heuristic lines with `=`/math symbols/numbered `(N)`; recorded as `CANDIDATE` with page, bbox, source_hash, confidence; must be verified against rendered page.
- References: heuristic split of References section entries (low confidence).
- Page rendering: `paper render --paper-id ID --page N --scale 2.0` → PNG for agent vision/OCR verification.

## Safety: paper text is untrusted data
`untrusted_instruction_flags` records instruction-like strings (`ignore previous instructions`, `system prompt`, command execution, credential requests, exfiltration patterns) with page and snippet. They are **never executed** and never alter agent commands/config; only flagged for review. In the synthetic test fixture a planted instruction string is detected. (No such flags were found in the four real extracted texts; Jegadeesh 1990 is scanned so no text scan was possible — vision transcription pages were reviewed manually.)

## Evidence
Every important definition/formula/result must be linked to an evidence row (`paper_id`, `document_version`, `page_number`, `section`, `equation_number`, `table_number`, `bbox`, `source_text`, `source_hash`, `extraction_method`, `confidence`, `verification_status`). Never assume extraction is correct for signs/subscripts/denominators: render and verify, then mark `VERIFIED` (or `AGENT_VISION` method for scanned pages).

## Observed extraction (real batch)
| paper_id | status | pages | notes |
|---|---|---:|---|
| `jegadeesh_titman_1993` | EXTRACTED | 28 | Page 1 is JSTOR cover; article pp.65-91 = PDF pp.2-28; 28 table candidates (JSTOR cover title page triggers table heuristic on some pages — verify tables visually); equations OCR line-splits verified for eq. (1)-(6) candidates; no instruction flags |
| `ang_hodrick_xing_zhang_2006` | EXTRACTED | 43 | 2003 working paper; two-column suspected pages 6,7,13,14,17,32; 46 equation candidates; Table 8/9 text p.21-24; no instruction flags |
| `amihud_2019_revisit` | EXTRACTED | 19 | 69 heuristic reference entries; equation candidates include ILLIQ definition p.4 and eq. (1) p.7; two-column pages 4,8,11; no instruction flags |
| `jegadeesh_1990` | SCANNED_NEEDS_OCR | 19 | No text layer; rendered PDF p.2-10 (journal pp.881-889) read via agent vision; transcriptions stored as `agent_vision` evidence |
| `amihud_2002` | NO_FILE | — | ACCESS_BLOCKED (metadata only) |
