# Phase 5 Design — AI Paper Research & Replication

**Branch**: `phase5-paper-research-replication` (base `main` @ `0f9aa4b`)
**Data version**: `dv_2718f96460ed` (warehouse `/Users/zhiyutian/quantlab/data`, read-only)
**Artifacts**: `/Users/zhiyutian/quantlab/artifacts` (paper library under `artifacts/papers/`, Phase 4.1 studies under `artifacts/research/phase4_1/`)
**Stage**: all historical 2016–2025 / 2019-07..2025-12 results remain **EXPLORATORY**; true prospective records = 0. The agent runtime is Claude Code / Codex / Orca; QuantLab provides deterministic CLI tools, protocol, operators, data, engine and knowledge store (no custom LLM agent framework).

## 1. Two outcomes

**(A) Phase 5.0 trust fixes + capability.** Fix known Phase 4.1 trust issues before any paper research:
- Quality gate statuses derived from actual evidence (delisting data quality vs settlement policy, tradability from run statistics, reproducibility levels; fault-injection tested).
- Cross-section transforms respect the effective experiment universe by default (with explicit `base` / `fixed` reference universe), propagating to cache keys, lineage, analytics and statistics.
- Composed feature expressions (features may reference earlier features; type/cycle/undefined/time-dependency validation, provenance, common-subexpression reuse, truncation safety).

**(B) Paper research pipeline + real studies.** Registry → reader → understanding/evidence → formula translation → feasibility/replication planner → Spec V2 generation → generic execution → comparison → knowledge base → reports → skills → real paper studies 001–004, cross-paper analysis, independent reviews, frozen-code blind test.

## 2. Phase 5.0 fixes (as built)

### 2.1 Quality gate
- `executor.ResearchExecutor._qg_delisting`: status = worst(raw bias-audit data-quality level, settlement-policy status); raw level/metrics preserved; policy never upgrades a data-quality FAIL.
- `_qg_tradability`: evidence-derived components — capital utilisation (avg cash / positions), fill rate proxy, rejected orders + unfilled reasons, suspensions, limit-price coverage (bias audit execution metrics), board lots/T+1, liquidity constraints (open_full flagged WARNING), cost model, delisting settlement. Overall = worst component (FAIL > INCONCLUSIVE > WARNING > PASS). Registered as additive `tradability` QG check when supplied (legacy 20-check callers unchanged).
- `_qg_reproducibility`: explicit levels `traceable`, `artifacts_complete`, `cache_verification`, `independent_recompute`, `numerically_equal`, `fully_identical`. plan/spec/data hashes alone = traceability only → INCONCLUSIVE (critical) unless independent recompute evidence is supplied (e.g. `reproduce --mode full`). Missing artifacts → WARNING; hash mismatch/different → FAIL.
- `benchmark_validity`: status key read from `overall_status | status | level` (fixes cross-validation key mismatch); cross-validation recomputed per period from baseline experiment records so cached runs and multi-period (full + aligned) studies persist results; tradable-EW reference failures disclosed as WARNING not PASS/FAIL of the market benchmark.
- matched-random: report key = `mode` + `seed` (`randomized_matched_sampling_seed{s}`) so randomized seeds no longer collide; `report_name` recorded in result and payload metadata (`mode`, `seed`, `seed_recorded`, `sampling`).
- empty-slice `np.nanmean` warnings suppressed with explicit errstate/warning context in universe amount filters; no silent data fabrication.
- holdout check: EXPLORATORY viewed history is WARNING (not PASS); `formal_alpha_allowed` remains false for any non-PROSPECTIVE stage.
- Tests: `tests/unit/test_phase5_0_fixes.py` (fault injection: critical FAIL → overall FAIL and blocks formal/exploratory; non-critical FAIL preserved; missing evidence → INCONCLUSIVE; WARNING propagation; delisting/tradability/reproducibility level tests).

### 2.2 Effective-universe cross-section transforms
- Transform option `reference_universe`: `effective` (default — current experiment's universe), `base` (plan base spec universe), `fixed` (base universe overlaid with `fixed_universe` filter mapping).
- `_universe_mask` applies all engine filters including `min_avg_amount_20`, `min_market_cap`, `max_market_cap` (previously missing from transform/analytics eligibility), price, boards, markets, listing age, ST/suspension.
- Variant experiments that change universe recompute transforms on the effective universe via `_get_transform_grid`, cached under a cache key that includes `reference_universe_mode`, `reference_universe_signature`, `base_universe_signature`; lineage metadata records both signatures and stats; experiment records include `transform_reference` (effective universe signature, differs-from-base flag, transform artifact and stats).
- All cross-section ops (rank/percentile/zscore/normalize/winsorize/quantile_group/neutralize/residualize/industry_neutralize/market_cap_neutralize) restrict computation to the reference universe. Elementwise ops record lineage universe metadata.
- Compiler transform cache keys include the normalized reference-universe params and plan universe signature. Analytics/attribution/matched-random eligibility use `_universe_mask` evaluated on the plan base spec universe; variant experiments that override the universe get effective-universe transforms and backtests, but variant-specific analytics/attribution/matched-random are not separately computed (scope limitation documented in PHASE4_1_CORRECTIONS; all current paper studies share one universe so results unaffected).
- Independent verification in `tests/unit/test_phase5_0_fixes.py`: variant rank recomputed by numpy on the effective universe; variant mask exclusion; distinct artifact/cache keys; base/fixed reference universe reuse.

### 2.3 Composed factor expressions
- Features may reference other declared features in string form (`negate(return_20)`) or structured form (`{"feature": "return_20"}` / `{"op": "feature_ref", "name": ...}`).
- Validation: undeclared references (`E_UNDEFINED_FEATURE`), feature names colliding with fields/functions, cycles (`E_CYCLE`), no-field constant features; dependency order (`feature_dependency_order`); expanded AST (pure primitive composition) used for dependency collection/hash/truncation; provenance (fields, existing factors, transitive features, max lookback, cross-section, available_at=close of day t, uses_future_data=false); `time_dependency` block; `referenced_features` in compiler dependencies and unused-reference checking.
- Evaluation: dependency-ordered evaluation reuses referenced feature arrays (`feature_arrays` in `Evaluator`); identical resolved ASTs share one content-addressed artifact (common-subexpression reuse); truncation test evaluates expanded AST so appending future rows cannot change past values.
- New generic time-series operators: `rolling_beta(y, x, window)` and `rolling_residual_std(y, x..., window, min_observations, ddof, add_constant)` (trailing OLS; used for idiosyncratic-volatility style factors).

## 3. Paper research architecture (`src/quantlab/papers/`)

| Module | Responsibility |
|---|---|
| `registry.py` | SQLite paper registry (`artifacts/papers/registry.sqlite`): papers + versions + provenance; DOI/hash/title-similarity dedupe; version linking; idempotent import; metadata from Crossref/OpenAlex (explicit network fetch only); local PDF stored under `artifacts/papers/files/<sha256>.pdf` (never committed). |
| `reader.py` | PDF text/sections/tables/equations/references/page rendering (`pdfplumber`/`pypdf` text, `pypdfium2` render), scanned-PDF detection, extraction quality checks, untrusted-content instruction flags; evidence records (`paper_id`, `document_version`, page, section, equation/table number, bbox, `source_text`, `source_hash`, `extraction_method`, `confidence`, `verification_status`). |
| `understanding.py` | 30-field understanding schema with per-field status EXTRACTED/VERIFIED/AMBIGUOUS/INFERRED/MISSING/CONFLICTING + evidence refs; assumptions kept separately in `replication_assumptions`; formula cross-check protocol record. |
| `formula_translation.py` | Equation → variable map → math → typed AST → operators → independent numpy reference evaluation (`reference_eval`) → hand-checkable example → numerical consistency + truncation test → capability gap detection; never silently alters formulas. |
| `planner.py` | Feasibility matrix (EXACT/APPROXIMATE/PROXY/UNAVAILABLE/NOT_APPLICABLE), replication classification (EXACT_REPLICATION / CLOSE_REPLICATION / CONCEPTUAL_REPLICATION / CROSS_MARKET_REPLICATION / EXTENSION / NOT_FEASIBLE), outputs `replication_plan.yaml`, `data_gap_report.json`, `capability_gap_report.json`, `methodology_diff.json`. |
| `spec_gen.py` | Generic paper-study config → four Spec V2 YAMLs (original-method, cross-market, tradable-constraint, robustness) with provenance chain Paper ID → Equation ID → Factor Expression → Research ID → Plan hash → Experiment ID → Artifact ID → Report ID. No per-paper Python. |
| `compare.py` | Compares local results vs original paper evidence; cross-paper standardized comparison; never labels cross-market as original replication. |
| `knowledge.py` | Local structured KB (SQLite, no vector DB): entities Paper/Author/Research Question/Hypothesis/Equation/Factor/Dataset/Methodology/Experiment/Result/Evidence/Limitation/Replication/Research Gap; relations CITES/EXTENDS/CONTRADICTS/SUPPORTS/REPLICATES/USES_FACTOR/USES_DATASET/DERIVED_FROM/SUPERSEDES/RELATED_TO; all claims carry claim_type (original_paper / quantlab_local / agent_inference / unverified_hypothesis). |
| `report.py` | Deterministic offline per-paper 27-section HTML/Markdown/JSON + Paper Research Dashboard HTML. |
| `pipeline.py` | Orchestrates import → extract → understand → translate → plan → compile → run → compare → report → KB (all CLI-invoked). |

Generic paper-method analytics live in `src/quantlab/engine/paper_methods.py` (monthly formation/holding, overlapping long-short portfolios, univariate/bivariate sorts, Fama-MacBeth cross-sectional regression with Newey-West, monotonicity, rolling/sub-period stability, theoretical long-short vs tradable long-only separation). They are registered as available operators and used through `paper method run` / `paper run`; no paper ID dispatch.

## 4. Paper studies (first batch)

- 001 Jegadeesh & Titman (1993) — medium-term momentum; formation/holding grids, skip-month, overlapping portfolios, winner/loser spread; A-share cross-market validation.
- 002 Amihud (2002) — ILLIQ formula, annual aggregation, cross-section/time-series regressions; A-share 20d/60d/120d comparisons and sign-flip explanation.
- 003 Ang, Hodrick, Xing & Zhang (2006) — total vs idiosyncratic vs aggregate volatility exposure; FF3 factors unavailable → documented approximation/gap.
- 004 Jegadeesh (1990) — short-term reversal/predictability; daily/weekly/monthly A-share tests; extreme-portfolio failure vs middle quantiles.
- Legal access is verified per paper; full text unavailable → recorded blocker, never abstract-only "replication". Cross-market A-share runs are classified **CROSS_MARKET_REPLICATION** (or lower), never original-market replication.

## 5. Evidence, review, blind test and acceptance

- Every formula/definition/result carries evidence (page/equation/table/bbox/source hash); paper text is untrusted research data (instruction-like strings flagged, never executed).
- Independent reviewer agents (Paper/Quant/Engineering) inspect code and artifacts; `docs/PHASE5_REVIEW.md`.
- Freeze source (`scripts/phase5_source_hash.py`, covering `src/quantlab`, `scripts`, `skills`); independent agent runs a 5th unseen paper blind via CLI/Skills/Spec V2 only; source hash before/after recorded; any gap repaired → re-freeze → brand-new paper.
- All 25 final acceptance questions answered with evidence/commands/artifact references in `docs/PHASE5_RESULTS.md`, separating implementation complete / tests pass / historical study valid / statistically significant / true forward validated.
