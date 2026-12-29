# Phase 6 Independent Adversarial Review

- **Role**: independent adversarial reviewer (fresh context; did not implement Phase 6 or Round 2).
- **Date**: 2026-12-29.
- **Branch / commit**: `phase6-autonomous-alpha-research` @ `bc0a85601aef8b90b1d5e335b4a7938c87bbbf1a` (working tree also has round-2 docs/configs, see below).
- **Data version**: `dv_c2545e79e4dc` (warehouse `/Users/zhiyutian/quantlab/data`, latest closed bar 2026-12-28).
- **Source hash before review** (`uv run python scripts/phase5_source_hash.py --json`):
  `c4224396410f9d792cffeb1aa831493e176c0d00ea156abcedd9804fcc404db2` (294 files over `src/quantlab`, `scripts`, `skills`).
- **Source hash after review**: `c4224396410f9d792cffeb1aa831493e176c0d00ea156abcedd9804fcc404db2` (identical; 294 files).
- **Files modified by this review**: only this file (`docs/PHASE6_REVIEW.md`). No source, config, test, doc or artifact was edited.

## Method and commands

Read the Phase 6 docs (`PHASE6_DESIGN.md`, `PHASE6_PROGRESS.md`, `PHASE6_RESULTS.md`, `PHASE5_CORRECTIONS.md`, `AUTONOMOUS_RESEARCH.md`, `RESEARCH_GAP_MINING.md`, `HYPOTHESIS_PROTOCOL.md`, `FACTOR_FACTORY.md`, `FACTOR_DEDUPLICATION.md`, `RESEARCH_SCHEDULER.md`, `RESEARCH_CRITIC.md`, `RESEARCH_TRIAL_LEDGER.md`, `ALPHA_LIBRARY.md`, `FORWARD_OBSERVATION.md`, `docs/research/phase6_*.md`), source modules (`src/quantlab/forward/`, `src/quantlab/phase6/`, `validation/{delisting_audit,independent_recompute}.py`, Phase 6 CLI/tests/configs), and artifacts under `/Users/zhiyutian/quantlab/artifacts`. Ran only fast read-only checks:

```bash
export QUANTLAB_DATA_DIR=/Users/zhiyutian/quantlab/data QUANTLAB_ARTIFACTS_DIR=/Users/zhiyutian/quantlab/artifacts
uv run python scripts/phase5_source_hash.py --json
git log --oneline -8; git status --short; git diff --stat
uv run quantlab data status --json
uv run quantlab forward status --json
uv run quantlab forward audit --json
uv run quantlab ledger summary --json
uv run quantlab hypothesis validate --id <id> --json   # all autonomous payloads
uv run quantlab memory list --json                      # ids 59–63
uv run ruff check .
uv run pytest tests/unit/test_phase6_platform.py tests/integration/test_phase6_cli.py -q
uv run pytest --collect-only -q
uv run pytest --collect-only   # 430 tests collected in 0.43s
```

Full-pytest evidence: `/tmp/pytest_final.log` shows the 430-test run with no failures and one skip; coordinator-reported final state is 429 passed / 1 skipped (consistent with 430 collected). Targeted Phase 6 tests passed (19 node ids) and `ruff check .` printed `All checks passed!`.

## 1. Phase 6.0 — Forward observation

Verified from artifacts (not docs):

- `quantlab data status --json`: `data_version=dv_c2545e79e4dc`; live check not repeated (no network); `forward status --json` reports `warehouse_latest_bar=2026-12-28`, `expected_latest_closed_trading_day=2026-12-28`, `data_fresh=true`, `n_strategies_registered=9`, `n_observations=9`, `n_true_prospective=0`, `n_backfilled=9`, `n_invalid=0`, `counts_by_lifecycle={INSUFFICIENT_DATA: 9}`.
- `artifacts/forward/reports/forward_report.json`: every observation has `provenance=BACKFILLED`, `signal_date=2026-12-28`, `target_execution_date=2026-12-29`, `generated_at=2026-12-29T04:02:35Z` (12:02 CST, after the 09:30 CST target open), `source_data_hash=dv_c2545e79e4dc`, `evaluation_status=INSUFFICIENT_DATA`, `realized_return=null`. Timestamps/cutoff ordering is internally consistent and no simulated timestamp was used.
- `forward audit --json`: `n_observations_checked=9`, `n_issues=0`, `audit_ok=true`.
- Next legal true-prospective window (2026-12-29 close data for 2026-12-30 open) is correctly described; no timers installed; no broker/live orders.

Assessment: honest, correctly labelled, **true prospective count = 0**; no future-data leak observed.

## 2. Phase 6.1 — Phase 5 corrections

- **Delisting audit** (`artifacts/research/phase6/delisting_audit.json`): `raw_audit_metric` reproduces 163/253 = 0.6442687747; restricted 162/226 = 0.7168141593; classification counts `ALIGNED=162, INSTITUTIONAL_RULE_DIFFERENCE=62, AUDIT_RULE_ERROR=27, UNCERTAIN=2, REAL_DATA_ERROR=0` (sum 253). Run-impact haircut scenarios match `PHASE6_RESULTS.md`: e.g. `p31_rev20_frozen_valid_observations` settlement gross 404,333.12, baseline final NAV 21,064.82, 50/80/100% -> −181,101.74 / −302,401.68 / −383,268.30; `p33_exp0_B` gross 3,130,971.64, final NAV 727,007.37. Threshold was **not** relaxed; recommendation says fix audit-window denominator and report haircut sensitivity.
- **Effective universe / QG summary**: `tests/unit/test_phase6_platform.py::test_effective_universe_consistency_and_qg_summary` exists and passes (synthetic two-universe test, 60 vs 50 names); `test_quality_gate_summary_propagation` exists and passes. All 13 round-1 studies carry `quality_gate_summary` with `overall_status=WARNING`, `critical_failures=[]`, `noncritical_failures=["delisting"]`, `inconclusive_checks=["reproducibility"]`, `exploratory_allowed=true`, `formal_alpha_allowed=false` (verified in `studies_summary.json`).
- **Independent recompute** (`artifacts/research/phase6/independent_recompute/independent_recompute_summary.json`): `all_equivalent=true`; `research_003_low_volatility` = `NUMERICALLY_EQUIVALENT` (features 3, transforms 9, experiments 24/24 equal, analytics/benchmarks 33/33 equal, baseline 327.914 s); `research_006_reversal_momentum` = `NUMERICALLY_EQUIVALENT` (features 7, transforms 2, experiments 18/18, analytics/benchmarks 27/27, baseline 216.603 s). Method states isolated artifacts root + fresh store + `force=True`, never reads baseline cache. Additive universe keys are explicitly ignored. No discrepancy found.

## 3. Phase 6.2–6.8 modules and artifacts

- Gap Miner: `phase6.sqlite` has 91 gaps; type distribution in `gap`/digest matches docs (DATA_QUALITY_GAP 22, STATISTICAL_TRADING_GAP 12, METHODOLOGY_GAP 18, CAPACITY_LIMITATION 4, CONTRADICTION 2, REPLICATION_GAP 6, REDUNDANT_FACTOR 4, REGIME_DEPENDENCE 12, RISK_EXPOSURE 1, RESIDUAL_SIGNAL 5, CROSS_MARKET_DIFFERENCE 5; UNEXPLAINED_RESULT 0).
- Hypotheses: 21 rows (12 round-1 versions incl. F v1/v2, 12 round-2 distinct + 1 duplicate probe). All 12 distinct autonomous payloads validate (`valid=true`, `valid_extended=true`, `duplicate_check.is_duplicate=false`); duplicate probe `phase6_h_auto_dup_probe` returns `is_duplicate=true`, similarity **0.9812** vs `phase6_h_a_reversal_tail` (`E_DUPLICATE_HYPOTHESIS`), confirming the claim.
- Trial ledger: 57 events (`pre_registration` 18, `run` 19, `hypothesis_proposed` 12, `conclusion_change` 5, `failure` 3); budget row `round2/phase6_round2_autonomous` max_hypotheses=5, max_experiments=60, max_configs=60, used_hypotheses=5, used_experiments=30; `used_configs=0` is a cosmetic bookkeeping inconsistency (configs executed = 30, as proven by artifacts).
- Factor Factory: 24 candidates in sqlite/`factor_candidates.json`; tests cover safe parser/canonicalization (`negate(x)` == `multiply(x,-1)`, rank/zscore), budget and similarity arrays.
- Critic: pre/post reviews in `artifacts/research/phase6/artifacts/critic/`; post-critic for all 5 round-2 studies has `n_checks=15, n_fail=1, n_warn=6, verdict=FAIL, independent_context=true`, with check `post_11_stat_vs_tradable=FAIL`, negative controls 8 PASS / 1 UNAVAILABLE / 0 FAIL (matches docs).
- Alpha Library: 19 version rows for 18 distinct `alpha_phase6_*` IDs (a_reversal_tail has v1 and v2; not duplicate registration). Round-1 statuses verified: A/C/D/E_decay REJECTED, B/E_turnover/F RESEARCHED. Round-2: 52w/illiquidity/reversal REJECTED, turnover_shock/skew RESEARCHED. No alpha is `FORWARD_VALIDATED`. Disclosed defect confirmed: `alpha_phase6_auto_reversal_regime` has `HAC_t=None`, `RankIC=None` (alphabetical-first `mkt_vol_pct` with `n_dates=0`), and `alpha_phase6_auto_turnover_shock` records `turnover20` t −6.33 instead of primary `turnover_shock` t −8.16.
- Memory: items 59–63 correspond to the 5 round-2 studies (verified via `quantlab memory list --json`).

## 4. Round 1 studies A–F

- Counts verified from `round1_run_summary.json` / `studies_summary.json`: 13 runs, **124 configs** total (24+20+22+22+2×7+14+8), ≤240 budget; all `COMPLETED`; elapsed 278.6/146.3/196.8/227.9/90–164/102.1/113.3 s; all QG WARNING.
- Headline numbers checked against `report.json`, `experiments.json`, `studies_summary.json` and diagnostics artifacts:
  - A: baseline −87.14%, Sharpe −0.623, MDD −90.41%, costs 406,960.67; band_1_5 −27.16% (aligned +9.78%); rev20 RankIC +0.0516 (t 7.78); band_top1 −0.0505 (t −4.21); rev20_cap_ind_liq +0.0459 (t 8.39). Match.
  - B: raw_low_max −48.81%, rev_control_max −68.59%, max_control_rev +94.84% (Sharpe 0.487), bivariate −20.23%, reversal_exclude_high_max −57.48%, rev_cap_ind −71.08%, max_cap_ind −2.85%; ICs max21 −0.0630 (t −10.66), rev20_resid_max +0.0305 (t 4.46), rev_plus_low_max +0.0668 (t 12.45). Match.
  - C: vol20 −35.89% (Sharpe −0.307), ivol21 +2.9% doc / headline baseline vol20; ICs vol20 −0.0595 (−7.60), ivol21 −0.0737 (−12.19), ivol_given_vol −0.0343 (−6.00), vol_given_ivol +0.0023 (0.31), low_both +0.0670 (9.52). Match.
  - D: baseline +318.73% (Sharpe 0.798, MDD −46.1%, costs 451,561.56); cap-neutral +130.81%, nonlinear +93.43%, industry +201.36%, multivar −70.39%, full_controls −63.43%, double_sort −1.70%, adv20 fill +333.11%, prev-volume +330.80%, sqrt impact +228.80%, 2x cost +215.85%; ICs low_amt −0.0588 (−7.90), full_controls −0.0025 (−1.17), multivar −0.0016 (−0.74). Match.
  - E: turnover baseline +318.73%, biweekly identical (override limitation disclosed), monthly +300.58%, buffer +321.94%, min_hold +270.10%, max_turnover +321.91%, reversal_monthly −70.29%; decay IC table 1d→60d values match doc (e.g. low_amt −7.90 at 5d, −8.90 at 60d; rev20 +7.78 at 5d). Match.
  - F: yearly returns, MDD −46.1% recovery 657 days, top-year share 31.5%, top10 14.4%, delist P&L −150,321, 45 bear episodes, 2,379 stale rows — all present in `phase6_f_tail_risk_diagnostics.json` / report. Match.
- Pre-registration sign/path errors are present in the immutable payloads and disclosed in docs, not silently fixed: A `rev20 hac_t <= -2` (observed +7.78); C `ivol_given_vol >= 2` (observed −6.00); D `low_amt_full_controls >= 2` (observed −1.17); E `low_amt >= 2` (observed −7.90); B acceptance path `experiments.rev_plus_low_max` vs actual experiment `reversal_plus_low_max` (observed None). Study docs have a "Pre-registration sign/path caveat" section (uncommitted working-tree edits to the six study docs, +34/−5 lines, which add the caveat and hypothesis ID; they do not alter result numbers). This is honest reporting.
- No dedicated study-execution code: round-1 configs are pure Spec V2 YAML; the two authoring helpers `scripts/phase6_make_configs.py` and `scripts/phase6_write_research_docs.py` only emit YAML/docs text (see P3 finding).

## 5. Round 2 autonomous discovery

- Scope/compliance: 12 distinct evidence-backed hypotheses + 1 duplicate probe under `configs/research/phase6/hypotheses/autonomous/`; **5 selected**; **5 Spec V2 YAML** under `configs/research/phase6/autonomous/`; **30 executed configs** (5 × 6) verified in `experiments.json` and `run_summary.json`, ≤60 budget; engine elapsed sum **604.0 s** (123.681+106.423+134.381+121.253+118.283), peak memory 11,834 MB, ~68 min wall ≤120 min; source hash unchanged (294 files); no files under `src/`, `scripts/`, `skills/`, `tests/` changed; only allowed new config/doc files plus CLI/API artifacts.
- Pre-registration ordering: hypothesis recorded 04:08:18–04:08:43Z, `pre_registration` ledger events 04:13:19–20Z, runs started 04:13:25Z–04:21:43Z; spec_hash/plan_hash in docs match run artifacts (`18ce11f8dd437a03`, `af18f0de2b30bdb3`, `f3fdbfe...` = `f3fdbf24e8033961`, `d59b906a6614bc54`, `a512e50fb254c4b4`). Illiquidity `plan_hash` discrepancy is real and disclosed: registered `30be93ce7625a88b` vs run/plan.json `8af036df8986da9e`, identical spec_hash.
- Result numbers independently extracted from `report.json`, `experiments.json`, and `rank_ic_table`, all matching `docs/research/phase6_autonomous_discovery.md`:
  - S1 (52w high): dist52 IC −0.01731 (t −2.14), aligned t −2.26; resid +0.00254 (t +0.64); ret250 −0.02639 (t −3.70); baseline full −97.47% (Sharpe −1.641, MDD −97.68%, costs 322,721.90), aligned −95.83% (−2.055); acceptance REJECTED 0/2 passed, 2/2 rejections triggered; alpha REJECTED. Falsification reported honestly.
  - S2 (turnover shock): turnover20 −0.05059 (t −6.33), turnover_shock −0.03931 (t −8.16), resid −0.01939 (t −5.49, aligned −4.84); baseline −11.53% (0.079, MDD −58.01%, costs 442,767.91), aligned +62.11% (0.433); turnover20_low +132.31% (0.694, MDD −21.20%, turnover_annualized 11.91); resid_low −54.52% (−0.216); acceptance ACCEPTED 3/3; alpha RESEARCHED.
  - S3 (skew lottery): skew60 −0.03359 (t −8.89), resize −0.00962 (t −4.41, aligned −4.05), skew20 −0.03042 (t −8.61); baseline +36.16% (0.255, MDD −50.69%, costs 335,919.16), aligned +109.04% (0.630); resid_all −42.49% (−0.142); skew20_low −32.57% (−0.075); acceptance ACCEPTED 2/2; alpha RESEARCHED.
  - S4 (illiquidity regime): amihud20 +0.03552 (t 4.82), calm n=284 +0.02794 (t 2.87), stress n=220 +0.04447 (t 4.10, same positive sign -> fail), resid −0.00214 (−0.90); baseline −29.63% (−0.036), aligned −19.70%, amihud_low +8.79% (0.140), resid_high −98.49% (−1.892); acceptance REJECTED (aligned stress t 2.84 > −2); alpha REJECTED.
  - S5 (reversal regime): rev20 +0.05163 (t 7.78), stress n=220 +0.06843 (t 6.38, aligned 4.03), calm n=284 +0.03565 (t 4.38, aligned 3.97 triggers rejection), stress_resid +0.05373 (t 5.83), resid +0.03949 (t 7.29); baseline −87.14% (−0.623), aligned −82.32% (−0.902); resid −76.54% (−0.427); stress-only −17.70% (0.022), aligned −42.45%; acceptance REJECTED 2/3; alpha REJECTED.
- All QG summaries for the 5 studies: WARNING, `critical_failures=[]`, `noncritical_failures=["delisting"]`, `inconclusive_checks=["reproducibility"]`, `exploratory_allowed=true`, `formal_alpha_allowed=false`; truncation `max_abs_diff=0.0` for all features. No formal-alpha or forward claim found.
- Capability gaps (dividend field, group-mean operator, historical limit price, PIT fundamentals) are documented and the 4 NOT_RUN hypotheses are honestly left unrun; no fabricated results.

## 6. Dashboard, digest, skills, docs

- Dashboard: `dashboard.json` has `n_sections=20` and 20 section entries; generated 2026-12-29T05:10:09Z.
- Digest: 10 questions present (`research_digest.json`), not only best-strategy; forward status embedded. **But** questions 1 and 4 are materially misleading (see P2-2): "0 个 Phase 6 研究摘要" and "实际完成实验 0（队列 experiments_used 合计）" despite 18 study reports / 154 executed configs, because the digest reads an empty queue (`queue_jobs` table has 0 rows) and an empty Phase-6 study registry. Its hypothesis status distribution (`REGISTERED 6 / REJECTED 4 / DRAFT 9 / SUPPORTED 2`) is stale versus the ledger at review time (`DRAFT 9 / INCONCLUSIVE 2 / REJECTED 7 / SUPPORTED 3`), because final status updates landed at 05:10:21Z, 15 s after digest generation 05:10:06Z.
- Skills: 40 directories total; Phase 6 skills present: `quant-autonomous-research`, `quant-gap-mining`, `quant-hypothesis-generation`, `quant-factor-discovery`, `quant-factor-deduplication`, `quant-research-critic`, `quant-alpha-library`, `quant-forward-observation`, `quant-research-digest` (9). README/AGENTS/CLAUDE contain Phase 6 sections; `docs/research/phase6_autonomous_discovery.md` is complete and detailed.
- `docs/PHASE6_RESULTS.md` is still being finalized and at review time contains literal template placeholders `%%TESTS_SECTION%%` (line 111) and `%%PYTEST_SUMMARY%%` (line 140); `docs/PHASE6_PROGRESS.md` has 19/20 step checkboxes unchecked (only Step 1 `[x]`) while the log below records completion. See P2-1/P3.

## Findings table

| ID | Severity | Finding | Evidence (path:line / artifact) |
|---|---|---|---|
| F-1 | P2 | `docs/PHASE6_RESULTS.md` is not final: literal unexpanded template placeholders remain (`%%TESTS_SECTION%%`, `%%PYTEST_SUMMARY%%`); the tests/28-answers report is incomplete. (Earlier review snapshot also had `%%FREEZE_COMMIT%%`, `%%ROUND2_SECTION%%`, `%%ANSWERS_SECTION%%`; file was being edited concurrently, mtime 13:11 CST.) | `docs/PHASE6_RESULTS.md:111`, `:140` |
| F-2 | P2 | Research digest answers are misleading/internally inconsistent: Q1 says "0 个 Phase 6 研究摘要", Q4 says "实际完成实验 0（队列 experiments_used 合计）" although 13 round-1 + 5 round-2 studies (124+30 = 154 configs) executed; digest builds from queue (0 jobs) and a study-summary registry with 0 Phase-6 entries. Hypothesis status counts also stale vs ledger (digest 05:10:06Z vs hypothesis status events 05:10:21Z). | `artifacts/research/phase6/artifacts/digest/research_digest.json`; `phase6.sqlite` `hypotheses`/`hypothesis_events`; `queue_jobs`=0 |
| F-3 | P3 | `docs/PHASE6_PROGRESS.md` Steps 2–20 all still unchecked `[ ]` despite completed log entries (bookkeeping only). | `docs/PHASE6_PROGRESS.md:9-27` |
| F-4 | P3 | Doc/test-count mismatch: `PHASE6_RESULTS.md` line 140 says "18 个 Phase6 新测试", but the two Phase 6 test files collect **19** test functions (16 in `tests/unit/test_phase6_platform.py` + 3 in `tests/integration/test_phase6_cli.py`). Full suite collects 430. | `tests/unit/test_phase6_platform.py` (16 `def test_`), `tests/integration/test_phase6_cli.py` (3), `docs/PHASE6_RESULTS.md:140` |
| F-5 | P3 | Research authoring helpers `scripts/phase6_make_configs.py` and `scripts/phase6_write_research_docs.py` contain round-1 study-specific config/doc text (not dedicated execution logic; specs remain declarative Spec V2). They are inside the frozen source hash. Round 2 added no such scripts. | `scripts/phase6_make_configs.py:122`, `scripts/phase6_write_research_docs.py:42`; frozen hash 294 files |
| F-6 | P3 | Budget ledger shows `used_configs=0` while `used_experiments=30` and 30 configs ran (cosmetic counter mismatch). | `phase6.sqlite` `budgets` row `round2/phase6_round2_autonomous` |
| F-7 | P3 | Alpha Library primary-feature extraction picks alphabetical first rank-IC feature: `alpha_phase6_auto_reversal_regime` has `HAC_t=None/RankIC=None` (mkt_vol_pct n_dates=0), turnover_shock alpha records turnover20 t −6.33 instead of primary shock t −8.16. Disclosed by authors, not concealed, but remains a real implementation gap. | `phase6.sqlite` `alphas` payloads; `report.json` `factor_analysis.rank_ic_table` |
| F-8 | P3 | Illiquidity-regime registered `plan_hash 30be93ce7625a88b` differs from run/plan.json `8af036df8986da9e` (same `spec_hash d59b906a6614bc54`). Reproducibility traceability caveat; disclosed. | `docs/research/phase6_autonomous_discovery.md:68,73`; `artifacts/research/phase4_1/phase6_auto_illiquidity_regime/run_summary.json` |
| F-9 | P3 | Pre-critic keyword heuristic false positive: `phase6_h_auto_turnover_shock` v1 failed `pre_4_future_data_risk` on the word "future"; reworded to "forward return" in v2 before registration; v1 retained DRAFT. No post-result change, but heuristic is brittle. | `phase6.sqlite` `hypotheses` (turnover v1 DRAFT, v2 SUPPORTED at 04:09:37Z); pre-critic JSON `pre_..._turnover_shock_crit_2a1152670f41.json` |
| F-10 | P3 | Round-1 pre-registered criteria contained sign/path errors (A/C/D/E sign; B experiment path typo `rev_plus_low_max`). Honestly disclosed and not edited post hoc; indicates hypothesis authoring lacks an automated direction/sign sanity check. | `configs/research/phase6/hypotheses/phase6_h_{a,b,c,d,e}_payload.json`; study docs "Pre-registration sign/path caveat"; `studies_summary.json` acceptance |
| F-11 | P3 | Turnover reported in docs is `turnover_annualized` (e.g. 57.0 / 11.91), while `experiments.json` `metrics.turnover` is a different ~10× larger cumulative figure (e.g. 549.68 / 114.86). Consistent with `trading_cost.turnover_annualized`, so not a wrong number, but the label differs between artifacts and could confuse. | `report.json` `trading_cost.*.turnover_annualized` vs `experiments.json` `metrics.turnover` |

No **P0** (fabrication, look-ahead, false formal-alpha/forward claim, threshold loosening, data mutation) and no **P1** findings were found. The historical study numbers, pre-registration defects, delisting caveats, and capability gaps are all faithfully reported; the exposed defects are deliverable/documentation bookkeeping and disclosed limitation issues.

## Verified claims

| Claim | Status | Evidence |
|---|---|---|
| Source hash `c4224396…4db2` (294 files), unchanged before/after round 2 and review | VERIFIED | `scripts/phase5_source_hash.py --json`; `source_hash_freeze.json`; git status shows only allowed docs/configs untracked/modified |
| Data version `dv_c2545e79e4dc`, latest bar 2026-12-28 | VERIFIED | `quantlab data status --json`; `forward status --json` |
| 9 forward observations, 9 BACKFILLED, 0 TRUE_PROSPECTIVE, 9 INSUFFICIENT_DATA, audit OK | VERIFIED | `forward status/evaluate/audit --json`; `artifacts/forward/reports/forward_report.json` |
| Delisting 163/253=0.6443 raw, 162/226=0.7168 restricted, 0 real data errors, 62 institutional, 27 audit-rule, 2 uncertain; haircut scenarios | VERIFIED | `delisting_audit.json` (`raw_audit_metric`, `summary`, `run_impacts`) |
| Independent recompute research_003/006 NUMERICALLY_EQUIVALENT (3/3, 9/9, 24/24, 33/33; 7/7, 2/2, 18/18, 27/27) | VERIFIED | `independent_recompute_summary.json` |
| Round 1: 13 studies / 124 configs ≤ 240; QG WARNING all; A/C/D/E_decay REJECTED, B INCONCLUSIVE, E_turnover ACCEPTED, F TEXTUAL_ONLY | VERIFIED | `round1_run_summary.json`; `studies_summary.json` |
| Round 1 headline numbers (A–F) match docs/artifacts | VERIFIED | `report.json`/`experiments.json`/`studies_summary.json` (spot-checked all cited headline/variant/IC values) |
| Round 2: 12 distinct hypotheses + 1 duplicate probe (0.9812), 5 selected, 30 configs ≤ 60, 604.0 s ≤ 120 min, 5 YAML specs only under allowed dir | VERIFIED | hypothesis validate output; `run_summary.json`; `experiments.json`; git status |
| Round 2 result numbers S1–S5 match docs (IC, t, portfolio, acceptance, alpha statuses) | VERIFIED | `report.json`/`experiments.json` for `phase6_auto_*` (scripts extracted all values above) |
| Round 2 negative/falsified results reported honestly; 4 capability-gap hypotheses NOT_RUN | VERIFIED | study doc §5–6; payloads validate; no runs for those IDs |
| Trial ledger 57 events; budget 5/60/60; memory ids 59–63 | VERIFIED (used_configs=0 cosmetic, F-6) | `ledger summary --json`; `phase6.sqlite`; `memory list --json` |
| Dashboard 20 sections, digest 10 questions, 9 Phase 6 skills, README/AGENTS/CLAUDE updated | VERIFIED (digest content misleading, F-2) | `dashboard.json`; `research_digest.json`; `skills/`; docs |
| Tests: `ruff check .` clean; Phase 6 tests 19 passed; full pytest 430 collected (429 passed / 1 skipped per coordinator & log) | VERIFIED | command outputs above; `/tmp/pytest_final.log` |
| All studies EXPLORATORY; none FORWARD_VALIDATED; true prospective = 0 | VERIFIED | QG summaries; alpha statuses; forward status |
| `docs/PHASE6_RESULTS.md` final 28-question report complete | PARTIAL (placeholders, F-1) | `docs/PHASE6_RESULTS.md:111,140` |

## Residual limitations and capability gaps (disclosed, not defects)

- 2016–2025 (and loaded 2026) history was viewed in earlier phases; all Phase 6 studies are exploratory, not pristine OOS; no formal alpha; true prospective count 0 (first legal target 2026-12-30 open requires 2026-12-29 close data after 15:05 CST).
- Delisting alignment remains WARNING (0.6443 raw / 0.7168 restricted; 62 institutional suspension/process cases; 2 uncertain); delisting settlement haircut materially changes micro-cap/low-liquidity NAV; threshold not relaxed.
- QG noncritical failure `delisting` and inconclusive `reproducibility` hold for every study; SH/BJ historical ST unknown; free-float shares estimated for 253 delisted names; historical limit prices, opening-auction volume, calibrated impact unavailable.
- Platform has no PIT fundamentals/dividend yield field, no cross-sectional group-mean aggregation operator, no short leg, no broker/live execution, no timer installation, no embedded LLM/token budget accounting; `autonomous` yields `WAITING_FOR_AGENT` when no pre-registered runnable specs.
- Round-2 time-series regime features (`mkt_vol_pct`) have zero cross-sectional variance and cannot be standalone rank-IC factors (n_dates=0); documented.
- Alpha Library primary-feature metric extraction issue (F-7) and illiquidity plan-hash discrepancy (F-8) remain unresolved (both disclosed).

## Final verdict

**ACCEPT WITH FIXES.**

- No P0/P1 defects: no fabrication, no look-ahead, no false formal-alpha or forward-validation claims, no threshold loosening, no data mutation, no source or artifact tampering; source hash is identical before/after round 2 and review; all round-1 and round-2 numbers I checked reproduce from real artifacts; negative and falsified results (including pre-registered sign/path errors and capability gaps) are honestly reported.
- Required before final delivery:
  1. **F-1**: Fill or remove the remaining placeholders in `docs/PHASE6_RESULTS.md` (`%%TESTS_SECTION%%`, `%%PYTEST_SUMMARY%%`), recording the actual full-suite result (430 collected / 429 passed / 1 skipped) and ruff result.
  2. **F-2**: Fix research digest counts so questions 1 and 4 reflect executed Phase 6 studies/configs (not the empty queue), and regenerate the digest after final hypothesis status transitions (or note the as-of timestamp/state).
- Recommended minor fixes: uncheck->check progress steps (F-3), correct the Phase 6 test count in docs (F-4: 19 test functions), record `used_configs=30` in budget (F-6), Alpha Library primary-feature selection (F-7), and the illiquidity plan-hash traceability (F-8). These do not change any result or verdict.
