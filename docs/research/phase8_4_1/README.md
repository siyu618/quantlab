# Phase 8.4.1 — Independent Acceptance Deliverables (sanitized copies)

These files are sanitized, structure-preserving copies of the independent fresh
Agent acceptance outputs produced by the coordinator's sessions on platform
checkpoint `c93f117` (pre-acceptance-fix code). They are historical evidence and
were **not** rerun or edited to change research numbers.

| File | Session | Research ID |
|---|---|---|
| `acceptance_A_low_volatility.{md,json}` + `charts/acceptance_A_nav.svg` | A — Claude Code fresh worker (deepseek-reasoner, medium) | `acceptance_a_low_vol` |
| `acceptance_B_short_term_reversal.{md,json}` | B — Claude Code fresh worker (deepseek-reasoner) | `accept_b_reversal` |
| `acceptance_C_new_factor_research.{md,json}` | C — Codex fresh worker | `acceptance_C_amount_surprise20` |

Sanitization performed: absolute user-home private paths replaced with `$HOME/...`
(C reproduction command only); no credentials, raw data or unpublished ticker lists
were present. All JSON schemas, research definitions, metrics, warnings, failed
experiments, evidence paths and evidence IDs are preserved. Large artifacts remain in
the acceptance worktrees (git-ignored, not committed).

Platform gaps confirmed by A/B/C were fixed generically after acceptance (see
`docs/PHASE8_4_1_REVIEW.md` §Acceptance follow-up); acceptance numbers were preserved
exactly and not regenerated. Acceptance record-count labels (engine entries vs lab
workspace records on disk), HAC overlap sensitivity, frozen-H1 synthesis, protocol
deviations and metadata-touch disclosure are corrected in
`docs/PHASE8_4_1_CORRECTIONS.md`.
