# Phase 6 Design — Autonomous Alpha Research

- **Branch**: `phase6-autonomous-alpha-research` (base `main` @ `3e4cb56`)
- **Warehouse**: `/Users/zhiyutian/quantlab/data` (read-only unless an explicit incremental sync creates a new immutable version), data version at start `dv_2718f96460ed`
- **Artifacts**: `/Users/zhiyutian/quantlab/artifacts`; Phase 6 ledger/artifacts under `artifacts/research/phase6/` and `artifacts/forward/`
- **Status semantics used everywhere**: implementation complete / automated tests pass / historical study valid (EXPLORATORY only for viewed 2016–2025 history) / statistically significant / true forward validated are **separate** claims. This phase never relabels viewed history as a pristine holdout.

## 1. Project review (Step 1)

### What the existing system already does deterministically

| Capability | Existing module | Reused by Phase 6 |
|---|---|---|
| PIT warehouse + data versions + gaps | `storage/store.py`, `data/*`, `gaps.py` | data cutoff, source hash, forward ledger, gap evidence |
| Event-driven portfolio engine | `portfolio/engine.py`, `execution/*`, `accounting/*` | all first-round and second-round studies via Spec V2 only |
| Factor library + safe expressions | `factors/*`, `engine/expressions.py`, `paper_methods.py` | Factor Factory expressions, dedup, forward observations |
| Spec V2 / compiler / generic executor / lineage | `engine/{spec_v2,compiler,expander,executor,lineage,registry}.py` | every study A–F and autonomous study |
| Quality gate (20 checks) + bias audit | `agent/quality_gate.py`, `validation/bias_audit.py`, `engine/executor.py` | QG propagation fixes, critic inputs, alpha library |
| Research memory / registry | `agent/{memory,store,spec,workflow}.py`, `engine/registry.py` | gap miner, trial ledger, alpha library, digest |
| Paper registry / KB / replication plans | `papers/*`, `artifacts/papers/*` | gap miner inputs, paper-derived hypotheses |
| Shadow forward ledgers | `experiments/{shadow,phase35_shadow}.py`, `agent/shadow_eval.py` | compatible new `forward` ledger; legacy shadow untouched |

### What still requires an Agent (not platform code)

1. Economic interpretation of contradictions and unexplained results, and proposing genuinely new mechanisms.
2. Turning a mechanism into a safe expression/hypothesis outside the deterministic recipe space.
3. Independent review judgment where context cannot be mechanically derived.
4. Deciding whether an exploratory result deserves human attention.

Phase 6 therefore implements deterministic **tools, schemas, ledgers, budgets and gates** and exposes structured handoff (`autonomous plan/run/status`, `WAITING_FOR_AGENT`) instead of pretending an LLM ran inside QuantLab.

### Contradictions / unexplained results / gaps found in review

- **Reversal tail contradiction**: 20d reversal has strong Rank IC (weekly Rank IC +0.0512, HAC t 7.67 in Phase 5 cross-market study) while tradable long-only Top30 loses −84.94% (Phase 5) — extreme losers are distressed, illiquid, suspended/limit-down and concentrated in delisting-risk names. This motivated Study A.
- **Low-vol vs IVOL redundancy**: monthly long-short return correlation 0.93–0.94 on both full and aligned windows; both look like one risk cluster. Motivated Study C.
- **Low-amount / small-cap / Amihud cluster**: factor return correlations 0.67–0.94; Amihud residual FM beta flips sign after controls while low-amount long-only is +300.58% full / +317.22% aligned. Motivated Study D.
- **MAX**: US Bali–Cakici–Whitelaw (2011) high-MAX underperformance is conceptually opposite to Ang et al. IVOL; local MAX low-leg and reversal interaction untested jointly. Motivated Study B.
- **Momentum failure**: Jegadeesh–Titman 1993 cells insignificant on A-shares, 12-month S12 negative. Motivated decay study E and regime gap.
- **Delisting audit FAIL (alignment 0.6443)**: definition is "fraction of delisted symbols whose last valid bar in the audit window is within 30 calendar days of the official delist date", not raw coverage. Must be diagnosed per stock and not fixed by loosening the threshold.
- **Effective universe propagation (Phase 5 F8)**: transforms/backtests honored variant universes, but analytics/attribution/matched random still used the base spec universe. Fixed in Phase 6.1.
- **True prospective records = 0**: every prior shadow generation happened after the target open and/or on stale data; warehouse latest bar was 2026-12-23 while local date was 2026-12-29. Phase 6.0 attempts a real incremental update (new data version, old versions preserved) and only labels TRUE_PROSPECTIVE when `generated_at < target_execution_time` and all inputs are ≤ data cutoff.
- **Capital/cost truth**: low-amount and micro-cap capacity numbers are model-conditional; historical results are not investable returns.
- **Viewed history**: 2016–2025 (plus loaded 2026) has been viewed repeatedly; no pristine holdout exists. Trial ledger tracks all attempts and observed intervals; statistical corrections (BH/Holm/DSR/PBO) must return `INSUFFICIENT_EVIDENCE` when assumptions fail.

## 2. Architecture

```
            Research Memory / Paper KB / Factor+Experiment+Model Registries / QG / Failures
                                          │
                              Phase 6.2 Research Gap Miner (12 types)
                                          │  gaps.sqlite / gap CLI
                              Phase 6.3 Hypothesis Generator (8 sources, immutable versions)
                                          │  pre-registration + duplicate check
                              Phase 6.6 Pre-Research Critic
                                          │
                              Phase 6.5 Research Scheduler (SQLite DAG, budgets, locks)
                                          │  autonomous plan/run/status/report
        Phase 6.4 Factor Factory ── safe expression AST / canonicalization / budgets
                                          │
                              Spec V2 → Compiler → Generic Executor → Lineage
                                          │  next-open, lots, T+1, costs, delisting settlement
                              Phase 6.7 Trial Ledger + statistical corrections (DSR/PBO/HAC…)
                                          │
                              Phase 6.6 Post-Research Critic + negative controls
                                          │
                              Phase 6.8 Alpha Library (separated dimensions, no auto-promotion)
                                          │
                              Dashboard (20 sections) + research digest (MD/HTML/JSON)

Phase 6.0 Forward Observation is an independent track: frozen 9 observation strategies,
write-once predictions, append-only evaluations, real timestamps only.

Phase 6.1 corrections: delisting alignment diagnosis, effective-universe unification,
QG summary propagation, real independent recompute evidence.
```

### Storage layout (no Kubernetes/Ray/vector DB/microservices)

- `<artifacts>/research/phase6/phase6.sqlite` — gaps, hypotheses (immutable versions), critic reviews, trial ledger & families, budgets, queue jobs, factor candidates, alpha library lifecycle.
- `<artifacts>/research/phase6/artifacts/` — exported JSON evidence (gaps, work packages, digest, dashboard, critic reports, recompute evidence).
- `<artifacts>/forward/forward.sqlite` + `strategies/*.json`, `predictions/<strategy>/<observation_id>.json`, `evaluations/<observation_id>/*.json` — immutable prediction payloads and append-only evaluations.
- Existing `artifacts/research/phase4_1/` (lineage/registry) remains the system of record for Spec V2 runs.

### Hard invariants

1. **No look-ahead**: only the existing safe expression parser/evaluator is used; arbitrary Agent Python is rejected by construction.
2. **Immutability**: registered hypotheses, frozen forward predictions, trial ledger events and QG artifacts are append-only / content-hashed; conflicting writes raise.
3. **No fabricated timestamps**: forward `generated_at` is real UTC now; `TRUE_PROSPECTIVE` requires `generated_at < target_open` and `data_cutoff <= signal_date < target_date`, with generated_at ≥ data availability.
4. **Budgets enforced**: finite loops only; queue/autonomous flags (`max_hypotheses`, `max_experiments`, `max_runtime_minutes`, `max_memory_gb`) actually stop execution; `NOT_RUN` retained.
5. **Statistical honesty**: DSR/PBO/HAC/bootstrap/block bootstrap/permutation/BH/Holm declare assumptions; insufficient data returns `INSUFFICIENT_EVIDENCE`; correlated trials use effective-trial disclosure, never blind independence.
6. **Alpha promotion**: historical results can never auto-promote to `FORWARD_VALIDATED`; only separate forward evidence may move shadow status and even then never to live trading.
7. **Effective universe**: every experiment/analytics/attribution/matched-random/report artifact records `universe_signature`, `universe_size_per_date`, `eligible_symbols_hash`, `exclusion_reasons`, `reference_universe`.

## 3. Module specifications

### 3.1 Phase 6.0 — Forward observation

- Frozen 9 strategies: theoretical EW, CSI500 (index observation), low amount, min float market cap (remediated float overlay), low volatility, IVOL proxy (`rolling_residual_std(daily_return, market_return, window=21)`), MAX lottery (low-MAX), 20d reversal negative control, random Top30 (pre-registered seed 20260101).
- Each strategy record freezes factor expression/version, strategy config, model version, universe definition, cost model, data cutoff, code fingerprint, observation start, evaluation protocol, payload hash.
- Prediction fields include all required names: `observation_id`, `strategy_id`, `strategy_version`, `generated_at`, `data_available_at`, `data_cutoff`, `target_execution_time`, `target_symbols`, `target_weights`, `expected_cost`, `execution_rules`, `source_data_hash`, `source_code_hash`, `immutable_prediction_hash`, `realized_execution`, `realized_return`.
- Provenance (`TRUE_PROSPECTIVE`/`BACKFILLED`/`INVALID`) is immutable; lifecycle (`PENDING`/`EVALUATED`/`MISSED`/`INSUFFICIENT_DATA`) is appended; `status` derives without overwriting provenance.
- Idempotency key `(strategy_id, strategy_version, target_execution_time)`; conflicting payload raises; identical is a no-op.
- CLI: `quantlab forward init|register|status|generate|evaluate|report|audit [--json]`. Legacy `shadow` commands remain unchanged.
- Optional scheduler examples documented only; no timers installed without owner authorization.

### 3.2 Phase 6.1 — Phase 5 corrections

- Delisting audit diagnostic (per-stock classification, counts, bar rows, holdings/trades impact, haircut scenarios 0/50/80/100%).
- Effective universe propagation across factor transforms, Rank IC, quantile, attribution, matched random, exposure, portfolio construction, backtest, benchmark, robustness and report; variant-universe analytics keyed by universe signature with metadata.
- QG summary exposes `critical_failures`, `noncritical_failures`, `inconclusive_checks`, `warnings`, `formal_alpha_allowed`, `exploratory_allowed` at top level and in executor summary.
- Independent recompute of ≥2 finished real studies in isolated output dirs with `force=True`, isolated lineage/cache, comparing features, signals, selections, fills, fees, NAV, risk, stats.

### 3.3 Phase 6.2 — Research Gap Miner

Deterministic extractors over Paper KB, memory, factor/experiment/model registries, QG reports, failed experiments, replication reports. 12 gap types; JSON schema; stable IDs; evidence refs; CLI `gap discover|list|show|search|prioritize|resolve`. Requires ≥15 distinct evidence-backed real gaps; duplicates merged by semantic signature, never padded.

### 3.4 Phase 6.3 — Hypothesis Generator

Full schema; 8 sources; enforce falsifiability (reject "find a better strategy" style); immutable versions after registration; parent/child lineage; lifecycle transitions; duplicate similarity check; CLI `hypothesis propose|validate|list|show|compare|register|reject`.

### 3.5 Phase 6.4 — Factor Factory + Deduplication

Safe existing parser only; 12 generation modes; canonicalization/AST hash/lineage/metadata; configurable budgets (depth/nodes/windows/variants/candidates) with no brute force/genetic/random enumeration by default. Dedup covers expression/AST/sign/proportional/monotone equivalence plus daily cross-sectional Spearman, factor-return correlation, signal/Top-N overlap, marginal/residual IC, exposure similarity, clustering and family assignment on an explicit common universe/time window; statistical similarity never deletes records.

### 3.6 Phase 6.5 — Scheduler & autonomous runner

Lightweight SQLite queue + DAG; 9 states; priorities combine economic rationale, evidence, novelty, difference, falsifiability, data availability, cost, expected information gain — never historical return alone; locks/idempotency/resume/retry/deps/parallel/memory/time budgets; `queue` CLI and `autonomous plan|run|status|report`; external LLM steps via structured handoff / `WAITING_FOR_AGENT`; token budget `unknown` if not observable.

### 3.7 Phase 6.6 — Research Critic

Pre (10) and post (15) checklists; applicable negative controls: negative control, permutation, random signal, style-matched random, cost sensitivity, liquidity constraint, subperiod stability, truncation, exposure attribution, multiple testing correction; unavailable checks explicitly marked. Independent review context is recorded (fresh agent/session) and not shared unreviewed conclusions.

### 3.8 Phase 6.7 — Trial Ledger & anti-overfitting

All hypotheses/parameters/directions/runs/failures/rejections/parents/family counts/observed intervals/pre-registrations/conclusion changes; statistical methods with assumption checks; effective independent trials for correlated experiments; budget governance stops new experiments at limit and preserves results.

### 3.9 Phase 6.8 — Alpha Library

Factor lifecycle DRAFT→REGISTERED→SCREENED→RESEARCHED→REJECTED/INCONCLUSIVE→SHADOW_CANDIDATE→SHADOW_RUNNING→FORWARD_VALIDATED→DEPRECATED/ARCHIVED; full metadata; leaderboard displays predictive / independence / tradability / stability / data quality / forward evidence separately; no auto-promotion; CLI extends existing `alpha` app compatibly.

## 4. First-round studies A–F (exploratory, pre-registered)

All through Gap → Hypothesis → Critic → Registration → Spec V2 → Generic Engine → QG → Review → Memory; no dedicated execution Python; total ≤240 independent backtest configs. Configs live in `configs/research/phase6/`. Every study is EXPLORATORY on viewed history; delisting/limit/suspension/cost diagnostics are post-hoc and not tradable signals where they use ex-post data.

- **A reversal tail**: regime/bands of 20d reversal (Top30 extreme, 1%, 1–5%, 5–10%, 10–20%, 20–40%, 40–60%, deciles), equal-weight/theoretical/tradable/cap/industry/liquidity neutral, tail diagnostics. Primary test: reversal gain mainly from avoiding winners vs buying extreme losers.
- **B MAX vs reversal**: raw reversal, raw MAX, reverse|MAX, MAX|reversal, bivariate sorts, exclude high MAX, reversal+low MAX, cap+industry neutral; controls vol/amount/cap/industry/recent return; independence & incremental IC.
- **C low-vol vs IVOL**: total vol, IVOL proxy, mutual residualization, cap/industry/MAX neutral, combined; cross-sectional & factor-return correlations, yearly correlations, incremental RankIC, marginal risk, costs; FF3 proxy difference.
- **D low-amount independence**: total/float cap, Amihud, turnover, MAX, vol, price, delisting risk; double sorts, multivariate residual, nonlinear cap control, within-industry, style-matched random, capacity, amount limits, impact sensitivity; verify prior +318.73%.
- **E signal decay**: factors low-amount, reversal, MAX, low-vol, IVOL proxy, Amihud; horizons 1/2/5/10/20/40/60; IC/RankIC decay, autocorrelation, turnover, half-life, net return; weekly/biweekly/monthly/buffer/rank threshold/turnover cap.
- **F return sources & tail risk**: yearly/per-stock/Top10/Top50 contribution, best/worst 10-day contribution, remove-extreme-day/stock sensitivity, delisting loss, suspension frozen cash, bear-market performance, MDD recovery; ex-post sensitivities only.

## 5. Second-round independent autonomous discovery

After platform completion: commit + record git commit and source hash over `src/quantlab`, `scripts`, core skills/operators; freeze. An independent-context Agent reads real memory/KB/failures, runs Gap Mining, proposes ≥10 evidence-backed hypotheses distinct from A–F (new economic mechanism, not window/topN/frequency tweaks), duplicate check, independent pre-critic, selects ≤5 by value/cost, pre-registers hypothesis+acceptance before unknown results, generates Spec V2, runs (≤60 configs, ≤120 min), independent post-review, saves memory. No source modification; verify source hash before/after identical. Record capability gaps/failures; negative results are success if falsified.

## 6. Dashboard, digest, skills, tests, deliverables

- Offline HTML dashboard with 20 sections, reusing report machinery; `quantlab research digest` outputs MD/HTML/JSON answering 10 digest questions, never only the best strategy.
- 9 Agent Skills (`quant-autonomous-research` unified entry + 8 sub-skills), AGENTS/CLAUDE updated.
- Tests covering every module and synthetic fixtures: true signal, pure random, collinear factors, future-leak factor, survivorship-biased data, single extreme event, many random factors (false discovery rate/correction behavior); effective universe consistency, QG propagation, independent recompute, autonomous E2E.
- Docs listed in the owner specification; independent adversarial review; final 28-question report with artifact/command evidence.
