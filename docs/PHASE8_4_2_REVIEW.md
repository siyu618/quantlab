# Phase 8.4.2 — Self-review (implementation stage)

Status: **self-review (implementation stage) + independent acceptance A–D completed +
independent review round 1 A–D completed at `a05d30b` (FIX REQUIRED, 0 P0) + independent
review round 2 A–D completed at `218428c` (FIX REQUIRED, 0 P0, 4 P1) + independent
review round 3 A–D completed at `402c07a` (PASS A, B, C, D; 0 P0, 0 P1, non-blocking P2
notes documented), with all P1 and feasible P2 findings fixed on this branch**. Fresh independent acceptance A–D is recorded
in `docs/research/phase8_4_2/` (summary in `docs/PHASE8_4_2_RESULTS.md` §9); the
independent review round 1 and round 2 reports are summarized in the sections
"Independent review round 1 (a05d30b) findings and fixes", "Independent review round 2
(218428c) findings and fixes" and "Independent review round 3 (402c07a) verification"
below, and acceptance-report corrections are in
`docs/PHASE8_4_2_CORRECTIONS.md`.

## Defects found during implementation and fixed

| # | Issue found | Impact | Fix |
|---|---|---|---|
| 1 | Setting `LC_ALL=C.UTF-8` in the sanitized subprocess environment caused the spawned pytest subprocess to segfault (exit -11) on macOS | workspace tests failed spuriously | removed locale overrides from `_sanitized_env` (Python defaults to UTF-8 on macOS; no locale env leak) |
| 2 | Cancellation race: external `cancel` wrote flag + sent SIGTERM; child exited before the monitor's next 0.2 s poll, so final status became `FAILED` instead of `CANCELLED` | cancel reported `cancelled: false` | monitor now checks cancel flag after wait and marks `CANCELLED`; integration test asserts cancel works and is idempotent on terminal records |
| 3 | Two `factor run` calls within the same second produced the same experiment id (name+timestamp hash), second refused by immutable experiment guard | rapid runs failed | experiment id includes microsecond timestamp + factor id/version/frequency |
| 4 | Expression-factor reference comparison executed the safe expression engine even when `mode="reference"` | reference check could falsely PASS (comparing expression with itself) | reference mode always executes the independent `tests/reference.py` through the approved backend; absent approval → WARN `APPROVAL_REQUIRED` |
| 5 | Validation warm-up only `lookback*2+20`; with default universe `min_listing_days=250`, short validation windows had zero eligible stock-days | false coverage FAIL | `effective_warmup` accounts for PIT min listing age (~1.55×calendar) in validation/run/reproduce/test smoke |
| 6 | `factor register --version V` snapshot used version V but working `metadata.yaml` still had old version → `working_matches_latest` false | confusing mismatch after register | register updates working metadata version to match the snapshot (versions/experiments untouched) |
| 7 | `factor test` smoke loaded the full 10-year PIT panel for tiny sample checks | slow/memory heavy on real warehouse | smoke uses recent ~1-year window derived from `data catalog` max date; full validation remains on requested range |
| 8 | Test helper function named `test_factor` was collected by pytest from a non-test module | pytest collection error | renamed to `run_factor_test` |
| 9 | Duplicate/placeholder helpers and unused imports in new modules | lint/quality | cleaned; `ruff check .` clean |

## Boundary / honesty review

- **No false sandbox claim.** Trusted subprocess is labelled
  `REVIEWED_TRUSTED_LOCAL_SUBPROCESS_NOT_OS_SANDBOX` in approvals, execution records,
  validation output, Web API, Skills and docs; `limits_not_enforced` explicitly includes
  filesystem and network isolation. Container backend status is a live probe with evidence
  and install instructions; on this host it is `UNAVAILABLE` and never silently falls back.
- **No auto-approval / bypass.** `record_approval` rejects missing approver or review hash
  (`E_APPROVAL_INVALID`); execution lookup requires exact code/metadata/aux hashes; tests
  verify editing code or auxiliary files invalidates approval. No env/flag bypass exists.
- **No fabricated capabilities.** Unsupported frequencies fail metadata validation;
  container execution is not claimed verified; OS untrusted code execution is documented
  unavailable; no task-specific factor code or Skill answers exist (test asserts banned
  task terms absent from Skills).
- **Data honesty.** Factor slices contain only declared fields up to requested `end` with
  `labels_included: false`; PIT eligibility mask; forward labels and IC evaluation run in
  platform analytics. Tests verify no label fields exist and slice ends at `end`.
- **Immutability.** Version snapshots read-only + content hashes; metadata changes under
  same version rejected; completed experiment records cannot be overwritten; built-in
  factor cache untouched by custom flows (tested).
- **Derived from real bugs found by tests, not hardcoded results.** Acceptance A–D will be
  run independently by the coordinator.

## Post-checkpoint fix review — portfolio backtest integration

The checkpoint review below found that Python custom factors could not complete the full
research flow (Top30 portfolio backtest, costs, CSI500/random controls, robustness,
experiment archive, report, full recomputation reproduction). This was fixed generically:

- Added frozen external factor values as a first-class generic Spec V2 feature kind
  (`engine/external_factors.py`; additive `spec_v2`/`compiler`/`executor`/`report`/
  `expander`/`registry` changes) and a custom-factor -> engine bridge
  (`lab/custom_factor_backtest.py`, `lab/backtest_tools.py --custom-factor`,
  `--robustness`, `--variations`). No duplicate backtest engine, no factor-specific code.
- Defects found and fixed during this fix: (1) `run_backtest` custom branch fell through
  into the expression branch because the config condition was not `elif` (fixed); (2)
  feature dependency expansion had a list/set union error for expression features
  referencing external values (fixed); (3) `lab experiment list` compact view dropped
  factor lineage fields (extended); (4) value metadata lacked full lineage
  (metadata/content hashes, data_version, as_of, computed_at, period, run_id) required for
  backtest provenance (extended; backward-compatible readers); (5) factor-level
  reproduction wrote history records during study full reproduction (added
  `record_reproduction=False` + recomputed-value export).
- Verified by `tests/unit/test_phase8_4_2_backtest_integration.py` and
  `tests/integration/test_phase8_4_2_cli.py`: evaluate → validate → backtest (PIT universe,
  industry neutralization, costs, EW/CSI500/random_top_n, robustness sweeps) → immutable
  experiment records with factor lineage → report with `external_factor_provenance` →
  cache verification IDENTICAL → full reproduction recomputes approved factor code through
  the trusted backend (`external_factor_reproduction.classification=IDENTICAL`) and
  re-executes the engine in an isolated directory (`NUMERICALLY_EQUIVALENT` / `IDENTICAL`,
  baseline untouched). Unvalidated/missing/tampered/data_version/coverage/approval-removal
  rejection paths are tested; values after spec end are masked to NaN.
- The checkpoint limitation "Python custom factors are factor-evaluation assets only" is
  therefore **resolved for portfolio backtesting**; custom factors still never auto-enter
  paper trading or the formal strategy library (intentional).

## Remaining gaps / limitations (honest)

1. **Isolated container backend not verified live** on this host (Docker daemon absent,
   Podman no machine, no Lima/Colima/VM images). Interface, live probe, `UNAVAILABLE`
   path and hardened command builder are implemented/tested structurally; actual container
   execution, network blocking, unmounted-data and read-only-mount tests remain unverified
   until an operator enables a runtime + sandbox image.
2. **Trusted subprocess is not an OS sandbox**: approved local code could still read other
   readable files or open sockets. Protection is explicit review/approval plus API-level
   data boundary and resource/cleanup controls.
3. **Paper trading / formal strategy library promotion remains forbidden/not implemented**
   for custom factors (research assets only). Portfolio backtesting is supported through
   frozen values (`lab backtest run --custom-factor`); a backtest window outside the factor
   run period or on a different data_version requires re-running the factor; the engine
   never executes factor code during backtest (only `reproduce --mode full` recomputes the
   approved code via the controlled backend). For external features the engine's truncation
   check relies on the recorded 3-way validation evidence plus full-reproduction value
   comparison rather than re-evaluating an AST.
4. **Validation cost**: Python validation executes code up to ~13 times (full, truncated,
   future-perturbed, sample baseline/repeat/permuted/NaN-injected/reference, short history).
   Full-market runs are bounded by the 15 min default timeout and 8 GiB RSS-poll limit but
   can be slow; sample checks are small.
5. **Validation cannot prove absence of look-ahead by itself**; relies on combined 3-way
   truncation/perturbation, PIT slice boundary and backend controls. `reference_comparison`
   is WARN when no independent reference is supplied; duplicate check compares against
   built-in factors on a small sample; static scan is advisory only.
6. **Web is read-only and minimal**: custom factor detail panel shows definition/code/
   validation/runs/experiments/reproduction/report path/text metrics; it does not render
   custom IC charts or expose new write endpoints. DEMO mode does not synthesize custom
   factors. Multiple workspaces defining the same custom `factor_id` resolve detail to the
   most recently registered asset (CLI `factor inspect` without `--research-id` errors when
   ambiguous).
7. **Test suite runtime**: validation tests spawn many subprocesses (synthetic data only);
   all other Phase 1–8.4.1 behavior preserved (full regression 721 passed / 2 skipped at the
   acceptance checkpoint; after review-round-1 fixes 732 passed / 2 skipped; final after
   review-round-2 fixes: 741 passed / 2 skipped, see RESULTS §3). Full reproduction of a custom-factor study re-runs both the approved
   factor code and all backtest experiments in an isolated directory (synthetic runs take
   seconds; real full-market runs are longer, bounded by the factor timeout).
8. **Independent acceptance A–D completed (reports in `docs/research/phase8_4_2/`; summary in RESULTS §9); independent review round 1 A–D completed at `a05d30b` and findings fixed (see below). Some optional full reproductions/liquidity variants were skipped and disclosed in the acceptance reports; acceptance report corrections are in `docs/PHASE8_4_2_CORRECTIONS.md`.**

## Self-review checklist

- [x] No core-source edit needed to add a factor; factor definitions generic.
- [x] Custom factors never auto-enter built-in registry / paper trading / formal library.
- [x] Approval bound to exact hashes; no bypass; no auto-approval.
- [x] Honest isolation claims everywhere; container UNAVAILABLE with instructions.
- [x] Resource limits enforced/monitored as documented; backtest engine not forced to 8 GiB.
- [x] Unified validation checks incl. 3-way truncation/future perturbation/permutation/
      determinism/NaN/short history/duplicate/reference/limits with samples/diffs.
- [x] Workspace layout/versioning/diff/restore/lifecycle/asset queries/reproduce.
- [x] Validated Python CustomFactor frozen values drive the existing generic portfolio
      backtest engine (PIT universe, neutralization, costs, EW/CSI500/random-control
      benchmarks, robustness/variations, immutable experiments, report, cache+full
      reproduction) without executing factor code in the engine.
- [x] Skills generic, Claude/Codex compatible, example executed in tests.
- [x] Read-only Web extension; GET-only preserved; artifact bytes unchanged in test.
- [x] Tests + ruff + frontend checks + full regression (see RESULTS).

## P1 platform fixes from independent acceptance A/D evidence

1. **Test-mode reference staging** — acceptance A/D `factor test` failed with
   `ModuleNotFoundError: No module named 'reference'` because `research_execution.py`
   test-mode staging copied only `factor.py` and the test file. Fixed: resolve workspace
   reference via `factor_reference_file`, stage read-only as `reference.py`, include all
   auxiliary file hashes (test + reference) in execution-layer approval matching, and give
   container test mode `PYTHONPATH=/work` so staged modules import. Regression test added
   (workspace test `from reference import compute_reference` passes; editing reference
   invalidates approval until re-approved; tests without reference still pass).
2. **Duplicate-factor blocking** — exact built-in duplicate (acceptance A Amihud 20d vs
   built-in `amihud_20`) blocked validation PASS/backtest. Fixed generically:
   `duplicate_factor` is a non-blocking informational WARN with full evidence and policy
   `NON_BLOCKING_BUILTIN_DUPLICATE_DISCLOSURE`; critical checks still FAIL/block; warnings
   and `duplicate_factor_evidence` retained in `validation.json` and propagated to backtest
   feature/spec lineage, report provenance and experiment records. Regression tests added
   (unit duplicate validation, inline CLI, web display, and duplicate-replica backtest with
   lineage). Docs/Skills updated consistently. Full regression 721 passed / 2 skipped at that
   checkpoint, ruff clean; remaining gaps from the section above are unchanged (container
   backend still UNAVAILABLE; no paper-trading/formal-library promotion; frozen-value
   period/data_version coverage; independent acceptance/review decisions remain with the
   coordinator).

### P1 fixes from independent acceptance D evidence (round 2)

3. **Immutable-spec preflight before writes** — a conflicting second `lab backtest run` on an
   existing `research_id` returned `E_SPEC_IMMUTABLE` after overwriting the workspace working
   `configs/spec_v2.yaml`. Fixed via read-only `engine.registry.preflight_register_spec`
   called before workspace init/config/registry writes; rejected attempts record only a
   FAILED experiment (error includes `[code=E_SPEC_IMMUTABLE]`) and leave working config,
   registry version/spec/plan hashes, report and study artifacts byte-identical. Test:
   `test_rejected_immutable_spec_does_not_mutate_working_config_or_artifacts`.
4. **Generic variation override application (transformations list / nested mappings)** —
   `{"overrides":{"transformations":[]}}` previously left signals bound to the removed
   transformation output and the executor used base-plan transform arrays, so config hash and
   metrics matched baseline. Fixed generically: signal remapping to transformation input
   features on removal, effective feature/transformation evaluation per experiment (cached),
   experiment cache keys including transformations/feature signatures, effective
   `config_hash` + `portfolio_config_hash` + `effective_spec_hash` and effective
   transformations/signal/overrides recorded in report and immutable lab experiment
   lineage. Test: `test_transformations_override_variation_removes_neutralization_generically`
   (baseline cap+industry neutralization vs raw_unneutralized production distinct config
   hash/returns; nested portfolio/cost overrides distinct; baseline equals baseline-only
   study). Full regression 721 passed / 2 skipped at that checkpoint, ruff clean; remaining
   gaps unchanged.

## Independent acceptance A–D (completed; review record)

Four fresh independent Orca workers (no development context) built custom factors from
Skills/CLI and completed test → validation → factor run → portfolio backtest → report →
reproduce on commit `e508243`. Full reports/JSON: `docs/research/phase8_4_2/acceptance_*.{md,json}`.
Summary: A Amihud 20d (`amihud_illiq_20@1.0.0`, validation PASS with non-blocking exact
`amihud_20` duplicate WARN, raw 5d RankIC +0.0352 t 4.78, liquidity-control residual −0.0301
t −7.85 sign reversal, Top30 primary cum −38.50% vs EW +56.93%, liquidity variant −98.56%);
B market-model residual vol (`mm_resid_vol@1.0.2/1.1.2`, validation PASS with `volatility_60`
WARN rank 0.9571, 60d/120d h5 RankIC −0.0629/−0.0545, Top30 cum +127.24%/+162.86% vs EW
+56.93%, attribution large `volatility_20` exposure, 120d full/liquidity skipped); C
downside/ordinary/upside beta (`beta_*@1.0.0`, validation PASS each, frozen hypothesis NOT
SUPPORTED: h5 RankIC −0.00430/−0.01271/−0.01053 all |t|≤1.46, Top30 cum −72.90%/−60.07%/
−43.85%, ordinary/upside full and liquidity skipped); D novel signed amount imbalance
(`signed_amount_imbalance_20@1.0.1`, validation PASS, h20 RankIC −0.03734 t −5.66, H4
tradability NOT SUPPORTED: primary −27.65%, raw −61.49%, liquidity −26.18%, costs 687,112).
All quality gates FAIL on survivorship/delisting; all results EXPLORATORY; failed attempts,
superseded versions and not-run items disclosed. Defects found and fixed on branch: test
staging reference (`e508243`), non-blocking duplicate disclosure (`e508243`), immutable-spec
preflight/no workspace mutation and generic transformation variation override (`5e78ce3`).
Independent review round 1 A–D completed at `a05d30b` (FIX REQUIRED, 0 P0); all P1 and
feasible P2 findings were fixed on this branch — see the next section.

---

## Independent review round 1 (a05d30b) findings and fixes

Independent reviewers A (validation/statistics/look-ahead), B (execution security/isolation/
limits), C (agent UX/CLI/Skills/catalog/Web) and D (assets/versioning/traceability/
reproducibility) reviewed the branch at `a05d30b` with no development context. All four
returned **FIX REQUIRED** with **0 P0**. Fixes were implemented in the code commit
`f936a83` (code/tests/frontend/Dockerfile) and the documentation/corrections commit that
follows it. Acceptance workspaces under `/tmp/ql_accept_842_*` and production data/DBs were
not modified; acceptance artifacts were not regenerated (explanatory corrections only, see
`docs/PHASE8_4_2_CORRECTIONS.md`).

### Reviewer A — custom factor correctness, statistics, look-ahead, validity

| Finding | Severity | Disposition | Fix / evidence |
|---|---|---|---|
| A-P1-1 validation could PASS with `n_compared=0` / vacuous look-ahead checks when finite support misses the midpoint cutoff | P1 | **Fixed** | `compare_arrays(..., min_overlap=10)`; `repeat_determinism`, `symbol_alignment`, `reference_comparison`, `truncation_check`, `future_data_perturbation` require ≥10 finite compared values; finite-rich sample/duplicate slices selected from `full_values`; finite-support-aware cutoffs (1–2, finite before and after; no cutoff → FAIL "look-ahead invariance NOT verified"); duplicate SKIP explicit with reason; regression tests `test_validation_no_vacuous_pass_all_nan_and_midpoint_empty_leak` |
| A-P1-2 quantile analytics hard-coded "5d" note and presented overlapping 20d forward-return compounding/Sharpe/annualized as weekly portfolio returns | P1 | **Fixed** | `quantile_analysis(horizon_days, frequency, signal_spacing_days)`: actual horizon in note/labels, `horizon_days`/`signal_spacing_days`/`overlapping_forward_returns`/`metrics_basis`/`overlap_warning`; non-overlapping horizon-aligned period series (`ceil(h/spacing)` stride) for cumulative/annualized/Sharpe/MDD and `group_mean_period_return`; `group_mean_weekly_return` null when horizon != spacing; `group_1_minus_last` keeps overlapping spread with overlap-aware HAC lag `max(4, ceil(h/spacing))`; report table uses `Mean period` + note/warning; acceptance D/RESULTS caveat in `PHASE8_4_2_CORRECTIONS.md`; direct tests in `test_quantile_horizon_labels_and_overlap_semantics` |
| A-P2-1 doc/evidence counts (validation 18/19, tools 79/13, tests, B sha sentence, D record counts) | P2 | **Fixed** | Docs/Skills/README/CLAUDE/AGENTS/acceptance reports corrected (see CORRECTIONS); REGISTRY/EXTENSION_AUDIT/DESIGN/TOOL_CATALOG updated |
| A-P2-2 lexicographic version ordering (`1.10.0` vs `1.9.0`) | P2 | **Fixed** | `parse_version_key` semantic numeric ordering in `list_versions`/`resolve_version`; test `test_semantic_version_ordering` |
| A-P2-3 `short_history_slice` indexing typo (`rows - rows`) | P2 | **Fixed** | recent rows `row_start = n_rows - rows`, `row_end = n_rows - 1`; test assertions in validation suite |
| A-P2-4 backtest did not require current Python approval or validation-period coverage | P2 | **Fixed** | `resolve_external_factor_for_backtest` requires latest validation record, validation period covering backtest window (`E_FACTOR_NOT_VALIDATED` with reason), current approval matching hashes + covering snapshot auxiliary hashes (`E_APPROVAL_REQUIRED`); tests in `test_backtest_preflight_rejects_unvalidated_missing_tampered_and_pit_violations` |
| A-P2-5 `reference_comparison` policy wording / narrow reuse regex | P2 | **Fixed** (policy kept optional per C-P1-1) | Reuse detection covers `import factor`, `from factor`, `importlib.import_module("factor")`, `exec`/`spec_from_file_location` on `factor.py`; DESIGN/Skills state optional reference (WARN unless reuse/mismatch) |
| A-P2-6 duplicate sampling heuristic | P2 | **Fixed** (disclosed) | Mean cross-sectional Spearman rank correlation across dates (fallback pooled) on finite-rich sample (~160 rows × 30 symbols) from `full_values`; pooled/mean fields, `method` evidence and docs/CORRECTIONS disclose heuristic, not full-panel dedup |
| A-P2-7 metadata_hash excluded direction/source/author; test/reference snapshot not checked | P2 | **Fixed** | `metadata_hash` includes `direction`, `source_type`, `source_reference`, `author_type` (documented; tests); workspace aux vs snapshot mismatch checked at approval/execution (`E_FACTOR_CONTENT_MISMATCH`) |
| A-P2-8 "excess ann vs EW" definition undocumented | P2 | **Fixed** | Definition added to `daily_summary.active_vs_ew` and report `excess_return.definition`: `252 * mean(daily strategy − daily EW)` arithmetic annualized active return, not CAGR difference; docs/CORRECTIONS |
| A-P2-9 failing re-validation left lifecycle VALIDATED / unreachable failure branch | P2 | **Fixed** | Lifecycle records `VALIDATING` at start timestamp; failure appends forced `VALIDATING` event with `validation FAILED (...)` reason (supersedes previous VALIDATED); metadata `validation_status=FAIL`; tests |
| A-P2-10 `prepare_full_reproduction` mapped `MISSING_ARTIFACT` to `NUMERICALLY_EQUIVALENT` and mixed classifications lost `FAILED` / uncaught CompileError | P2 | **Fixed** | Classification priority (FAILED/APPROVAL_REQUIRED > MISSING_ARTIFACT > DIFFERENT > NUMERICALLY_EQUIVALENT > IDENTICAL); registry returns structured `MISSING_ARTIFACT`/`FAILED` and wraps compile/execute errors; tests |

### Reviewer B — execution security, isolation, limits, data protection

| Finding | Severity | Disposition | Fix / evidence |
|---|---|---|---|
| B-P1-1 `E_EXECUTION_BUSY` leaked the PIT input slice `.npy` files | P1 | **Fixed** | `_ExecutionLock` acquired before `write_input_slice`; `input/*.npy` cleaned in every exit path including BUSY/exception (`input_artifacts_cleaned: true`, `input_slice: null`); regression assertions in `test_trusted_subprocess_limits_invalid_output_and_cleanup` |
| B-P2-1 `tmp_mb=512` reported but not enforced/undisclosed on trusted backend | P2 | **Fixed** (disclosed) | `tmp_quota_not_enforced` added to trusted `limits_not_enforced` and `backend_status`; docs/Skills limit table marks container-only |
| B-P2-2 container command mount mismatch, weak test-mode flags, no RUNNING/cancel, output uid | P2 | **Fixed** (structurally; backend still UNAVAILABLE) | Shared `_container_base_args`; `_container_command(code_dir, code_name)` mounts work dir `/code:ro` + `--code /code/<name>`; `_container_test_command` uses same hardening + `PYTHONPATH=/work`; `--name` + RUNNING record + runtime kill cancel; output chmod 0777 / ro mounts readable; semantic tests assert host/container path agreement and hardening flags |
| B-P2-3 docs claimed container runs need no approval | P2 | **Fixed** (policy: approval always required) | Code fail-closed (approval checked before backend selection); unapproved container → `APPROVAL_REQUIRED`; all docs/Skills/CLI strings aligned; `backend_status` container `requires_approval: true` |
| B-P2-4 local username/private path in tracked docs | P2 | **Fixed** | Replaced with `$HOME/.docker/run/docker.sock` in `RESEARCH_ISOLATION.md` and `PHASE8_4_2_RESULTS.md`; scan clean |
| B-P2-5 pure metadata reads opened RW (transient WAL sidecars in `data/`) | P2 | **Fixed** | `MetadataDB._connect_ro` uses SQLite `mode=ro` (+ `immutable=1` when WAL absent/empty) + `query_only=ON` for all read methods, returns defaults without creating missing DBs; test `test_warehouse_metadata_readonly_no_sidecars` proves no sidecars/mtime change |
| B-P2-6 approval is procedural, not cryptographic | P2 | **Fixed** (disclosed) | Documented in RESEARCH_EXECUTION.md, approval reference, Skills, CHANGELOG/CORRECTIONS; no false cryptographic claim |
| B-P2-7 workspace tests/reference could diverge from version snapshot at approval | P2 | **Fixed** | `auxiliary_snapshot_mismatches` enforced in `record_approval` and `execute_code` (`E_FACTOR_CONTENT_MISMATCH`); `factor restore` restores snapshotted tests; direct + CLI regression tests |

### Reviewer C — agent UX, Skills, CLI, tool catalog, minimal Web

| Finding | Severity | Disposition | Fix / evidence |
|---|---|---|---|
| C-P1-1 optional independent reference made validation FAIL (expression + reference; Python stub) | P1 | **Fixed** | Stub detection (`TODO: implement an independent reference…`) and unapproved/unavailable/not-completed reference → non-blocking WARN; optional non-executed reference excluded from `resource_limits`; expression factor + workspace reference PASSes; reuse/mismatch still FAIL; tests |
| C-P1-2 blocked validation overwrote prior PASS evidence/metadata | P1 | **Fixed** | `APPROVAL_REQUIRED`/`UNAVAILABLE` preflight returns ephemeral result (`persisted: false`), writes no evidence, mutates no metadata/lifecycle; tests `test_immutable_validation_evidence_and_blocked_preflight` + CLI |
| C-P1-3 container approval/availability semantics contradicted docs; UNAVAILABLE next_actions wrong | P1 | **Fixed** | Policy (a): approval always required (fail-closed) documented everywhere; status-specific `_validation_next_actions` for APPROVAL_REQUIRED/UNAVAILABLE (approve / `research execution backends` + install instructions) |
| C-P1-4 container mounts factor file at `/code` but runs `--code /code/factor.py` | P1 | **Fixed** (structurally; still UNAVAILABLE) | `_container_command` mounts work dir `/code:ro` and passes `/code/<name>`; shared hardened test-mode builder; Dockerfile shipped; structural/semantic tests |
| C-P1-5 tool catalog counts wrong (80/+14, CLAUDE 23) | P1 | **Fixed** | 79 total / 13 new documented in RESULTS/DESIGN/CATALOG/CLAUDE/AGENTS/README; CLI-only commands listed; CLAUDE 8.4.1 count clarified |
| C-P1-6 wrong/inapplicable `next_actions` (expression init, inline validate, lab backtest errors, UNAVAILABLE) | P1 | **Fixed** | Expression init next_actions edit metadata/register/validate only; inline validation next_actions use `factor evaluate`/`factor init --research-id <rid>` (no empty ids); `lab backtest run` uses `_emit_error` default code-specific actions (`_ERROR_NEXT_ACTIONS`/`_EXTRA_NEXT_ACTIONS`); UNAVAILABLE actions fixed; CLI tests assert shape/runnability |
| C-P1-7 `factor restore` did not restore snapshotted tests/reference | P1 | **Fixed** | `restore_version` copies `versions/<ver>/tests/*` into workspace tests/, reports `restored_files`/`workspace_tests_restored`; tests + docs |
| C-P2-1 `factor run --output` / persisted JSON omitted run linkage fields | P2 | **Fixed** | Persisted result and `--output` written after experiment creation/linkage (`experiment_id`, `run_id`, `lifecycle_updated_to_researched`, `artifacts`, `next_actions`, warnings); tests |
| C-P2-2 validation check count/critical metadata inconsistent | P2 | **Fixed** | 18 expression / 19 Python stated everywhere; `nan_inf`, `coverage`, `resource_limits` marked `critical: true` (all FAIL block); policy text updated |
| C-P2-3 acceptance B Markdown contradicted its evidence JSON on values SHA | P2 | **Fixed** (report corrected) | `acceptance_B_residvol.md` corrected (values sha identical; `identical=False` is overall classification); CORRECTIONS |
| C-P2-4 error codes absent from docs; `factor test` failure lacked output in envelope | P2 | **Fixed** | Added `E_FACTOR_TEST_FAILED`, `E_FACTOR_EXISTS`, `E_EXECUTION_NOT_FOUND`, `E_FACTOR_CONTENT_MISMATCH`, `E_FACTOR_VERSION_NOT_FOUND`, `E_INVALID_BACKEND` etc. to SDK/workflow/guide + next_actions; `failure_diagnostics` with stdout/stderr tails + `research execution status --run-id` action; tests |
| C-P2-5 editing `direction` (non-hashed metadata) silently ignored | P2 | **Fixed** | `metadata_hash` includes `direction`/`source_type`/`source_reference`/`author_type`; documented/tests |
| C-P2-6 Web exposed raw absolute paths and dropped run failure reason | P2 | **Fixed** | Custom artifact paths relativized under `artifacts/research/...`; `_compact_execution_web` includes `reason`, `warnings`, stdout/stderr tails, install instructions; `FactorDetailPage` renders reason/warnings; tests (frontend typecheck passed) |
| C-P2-7 stale/contradictory docs & status headers | P2 | **Fixed** | Stale test rows removed; 717→721→final count; 18→18/19; acceptance/review status headers updated; C/D historical defect notes cross-referenced to `5e78ce3`; README/CLAUDE/AGENTS updated |
| C-P2-8 "Skills/CLI only" overstatement and base-commit nuance | P2 | **Fixed** | RESULTS/CORRECTIONS wording changed to "Skills/CLI + disclosed docs/example configs, no platform source"; base-commit nuance documented; expression reproduce method string reworded |
| C-P2-9 operator instruction referenced non-existent `docker/Dockerfile.research` | P2 | **Fixed** | Minimal `docker/Dockerfile.research` shipped (not prebuilt/live-verified); instructions updated |

### Reviewer D — experiment assets, versioning, traceability, reproducibility

| Finding | Severity | Disposition | Fix / evidence |
|---|---|---|---|
| D-P1-1 re-validating an immutable version overwrote `validation.json` pinned by study specs → broke cache/full reproduction | P1 | **Fixed** | Append-only immutable `validation_records/val_<stamp>_<sha12>.json`; `validation.json` written once and never overwritten; `metadata.json` latest pointer + `validation_history`; latest record used by backtest resolution; re-validation after study still cache IDENTICAL + full succeeds; tests `test_immutable_validation_evidence_and_blocked_preflight` and duplicate-study re-validate→cache/full |
| D-P2-1 lexicographic version ordering (`1.9.0` over `1.10.0`) | P2 | **Fixed** | Semantic numeric ordering (`parse_version_key`); test |
| D-P2-2 `factor restore` omitted snapshotted tests/reference | P2 | **Fixed** | Same as C-P1-7; tests |
| D-P2-3 `MISSING_ARTIFACT` mapped to `NUMERICALLY_EQUIVALENT`; mixed classifications lost `FAILED`; uncaught `CompileError` | P2 | **Fixed** | Priority mapping + structured `MISSING_ARTIFACT`/`FAILED` return in registry (compile/execute wrapped); tests `test_factor_reproduce_manifest_tamper_and_missing_external_artifact` + `test_prepare_full_reproduction_classification_priority` |
| D-P2-4 `factor reproduce` ignored values manifest (`values_sha256`, `window_start_row`) | P2 | **Fixed** | Manifest verified before comparison (parquet sha vs `meta.values_sha256`, window_start_row vs lineage, identity hashes); mismatch → `DIFFERENT` with `manifest_issues`; tests |
| D-P2-5 identical study rerun reported COMPLETED with 0 ingested + conflict warnings | P2 | **Fixed** | `_record_fingerprint` ignores volatile `execution_time_seconds`; rerun reuses immutable records cleanly (`ingested=1`, no errors); test in duplicate study |
| D-P2-6 saved factor-run result artifact lacked run/experiment linkage | P2 | **Fixed** | Same as C-P2-1; tests |
| D-P2-7 lifecycle event bugs (unreachable failed branch, end-time VALIDATING) and REJECTED/ARCHIVED states have no CLI/API | P2 | **Fixed** (policy: docs for SDK-only states) | VALIDATING recorded at start; failure event with reason; REJECTED/ARCHIVED documented as SDK-only `append_lifecycle` (no CLI command) in SDK/DESIGN/Skills; tests assert lifecycle start/order/failure reason |
| D-P2-8 acceptance B false sha sentence | P2 | **Fixed** (report corrected) | Same as C-P2-3 |
| D-P2-9 acceptance D counts (8 vs 9 SUCCEEDED; 39 vs 40 execution records) and pre/post-fix `[code]` wording | P2 | **Fixed** (report corrected) | D report corrected; RESULTS §8 wording clarified; CORRECTIONS |
| D-P2-10 acceptance C discarded wrong-id attempt left stale `RUNNING` registry row/empty dir undisclosed | P2 | **Fixed** (disclosed) | Disclosure added to `acceptance_C_beta.md` and CORRECTIONS (no result lost; excluded from counts); platform does not auto-repair old registered RUNNING rows |

### Honest unresolved limits after round 1

- Isolated container backend remains **UNAVAILABLE** on this host; command builder, test mode,
  RUNNING/cancel and Dockerfile are structurally/unit tested only — real container execution,
  network-blocked/unmounted-data/read-only-mount behavior remain unverified until an operator
  enables a runtime and builds the image.
- Trusted subprocess is **NOT an OS sandbox**; approval is procedural (not cryptographic);
  `tmp_mb` quota is container-only; filesystem/network isolation not enforced.
- Custom factors never auto-enter paper trading/formal strategy library; legacy
  `factor neutralize/correlate/evaluate` reject custom factors (`E_UNSUPPORTED_CAPABILITY`).
- Validation checks cannot alone prove absence of look-ahead; duplicate detection is a
  sampled mean cross-sectional rank heuristic (not full-panel dedup); static scan is
  advisory; optional reference is non-blocking when missing/stub/unapproved.
- `REJECTED`/`ARCHIVED` lifecycle transitions are SDK-only (no CLI command).
- All 2016–2025 acceptance results are EXPLORATORY with quality gate FAIL
  (survivorship/delisting); skipped full reproductions/variants remain disclosed; a second
  independent review round is not claimed.

---

## Independent review round 2 (218428c) findings and fixes

Independent reviewers A (validation/statistics/look-ahead), B (execution security/
isolation/limits/data protection), C (agent UX/CLI/Skills/catalog/Web) and D (assets/
versioning/traceability/reproducibility) reviewed the branch at `218428c` with no
development context. All four returned **FIX REQUIRED** with **0 P0**; findings were 4 P1
and 19 P2/residual entries (several overlapping across reviewers, e.g. legacy hash and
Dockerfile items). Fixes were implemented on this branch (see the code/docs commit that
follows `218428c`). Acceptance workspaces under `/tmp/ql_accept_842_*` and
production data/DBs were not modified; acceptance JSON artifacts were not regenerated
(explanatory Markdown corrections only, see `docs/PHASE8_4_2_CORRECTIONS.md`).

### Reviewer A — round 2

| Finding | Severity | Disposition | Fix / evidence |
|---|---|---|---|
| A-P1-R1 engine backtest report quantile path (`executor.py:1774`) still omitted `horizon_days`/`frequency`, so `label_horizon != 5` reports said "5d forward returns" and compounded overlapping 20d returns as weekly | P1 | **Fixed** | `engine/analytics.quantiles` accepts `horizon_days`/`frequency`/`signal_spacing_days`; `executor.ensure_analytics` passes `label_horizon=horizon`, `frequency="weekly"`, `signal_spacing_days=5`; report JSON/MD/HTML render actual horizon, `Mean period`, note/warning; regression test `test_engine_backtest_report_horizon20_quantiles_and_excess_definition` asserts `horizon_days==20`, note "20d forward returns", `group_mean_weekly_return is None`, `overlap_warning`, non-overlapping basis; acceptance D §6.3/§6.5 caveats added (artifacts unchanged) |
| A-P2-1 look-ahead cutoffs sampled only midpoint/~75%; late-quarter leak passed | P2 | **Fixed** | `_choose_lookahead_cutoffs` adds the last finite-support candidate `hi` (last row with a finite value after it); tests: cutoff selection includes `hi`, final-quarter leak factor FAILs truncation/perturbation |
| A-P2-2 legacy `metadata_hash` compatibility | P2 | **Fixed** | Same as D-R2-P1 (scheme-versioned hashes, legacy comparison, idempotent re-register) |
| A-P2-3 `periods_per_year=52` hard-coded when `horizon == spacing` | P2 | **Fixed** | weekly keeps 52; otherwise `252/spacing` (daily h=1 → 252, monthly spacing 21 → 12); assertions added |
| A-P2-4 immutable validation record persisted `persisted: false` | P2 | **Fixed** | `persisted` set to `bool(save and research_id)` before serializing; test reads on-disk record `persisted is True` |
| A-P2-5 excess-return definition not rendered in HTML/MD | P2 | **Fixed** | `agent/report.py` section 10 renders `Definition: <excess_return.definition>` (HTML + Markdown); test asserts both |
| A-P2-6 `factor inspect` ignored auxiliary snapshot mismatch | P2 | **Fixed** | `inspect_factor` computes `auxiliary_snapshot_mismatches` / `missing_optional_files`; `working_files_match_registered_version` is false on blocking aux mismatch with reason; `factor versions` latest carries aux fields; tests |

### Reviewer B — round 2

| Finding | Severity | Disposition | Fix / evidence |
|---|---|---|---|
| B-N-P1-1 deleting optional `tests/reference.py` / `tests/test_factor.py` blocked execution (`E_FACTOR_CONTENT_MISMATCH`) and persisted validation FAIL | P1 | **Fixed** | `auxiliary_snapshot_mismatches` compares only present-but-changed / extra workspace files; snapshot-only files are optional (`auxiliary_snapshot_missing_optional`); validation reports no-reference WARN and PASSes; `factor test` runs smoke only when test absent; `factor run`/`validate` work; backtest approval coverage only requires present snapshot aux; unit + CLI tests |
| B-N-P2-1 `factor test` mismatch returned `APPROVAL_REQUIRED`/`E_APPROVAL_REQUIRED` with approve action | P2 | **Fixed** | `factor test` returns status `CONTENT_MISMATCH` → CLI `E_FACTOR_CONTENT_MISMATCH` with restore/register actions (no approve); `factor validate` returns ephemeral `CONTENT_MISMATCH` (`persisted=false`), consistent with approve/execute/inspect; CLI test |
| B-N-P2-2 `metadata_hash` schema change broke old version records | P2 | **Fixed** | Same as D-R2-P1 |
| B-N-P2-3 `Dockerfile.research` lacked runner deps and no `.dockerignore`/`COPY .` | P2 | **Fixed** | `.dockerignore` excludes data/artifacts/.venv/.git/web/node_modules/secrets; Dockerfile copies only `pyproject.toml` + `src/quantlab` explicitly and installs `numpy polars pyyaml pytest`; `quantlab.lab.__init__` uses lazy PEP 562 exports so runner/test path imports no duckdb/pyarrow/web; test asserts subprocess import graph + Dockerfile/.dockerignore content; docs updated |
| B-N-P2-4 container cancel hardcoded `docker`; no RUNNING/cancel test | P2 | **Fixed** | execution record stores `container_runtime`/`runtime` + `container_name`; cancel uses stored runtime → env → live probe (never hardcoded docker); fake-podman monkeypatched test asserts RUNNING fields and cancel `kill <name>`; container test mode `PYTHONPATH=/work:/opt/quantlab/src` |
| B-N-P2-5 non-empty WAL residual made `mode=ro` create `-shm` in data dir | P2 | **Fixed** | `_connect_ro` copies DB + non-empty WAL to a private temp dir, reads there (`mode=ro`, `query_only=ON`), removes temp dir; test on read-only target dir proves WAL rows visible and no sidecars/mtime change; clean-WAL path keeps `immutable=1` |
| B-N-P2-6 vacuous test assertion / standalone test ordering / CLI restore coverage | P2 | **Fixed** | tautological `smoke_limits` assertion removed; `_ensure_base_study` makes preflight + manifest tests order-independent standalone; new CLI test asserts restore then `factor test` PASS |

### Reviewer C — round 2

| Finding | Severity | Disposition | Fix / evidence |
|---|---|---|---|
| C-R2-P1 `versions/<ver>/validation.json` stayed a null placeholder forever for new Python factors | P1 | **Fixed** | `register_factor` writes no placeholder; `write_validation_record` replaces absent/legacy-null `validation.json` exactly once and never overwrites existing non-null records; first executed validation writes the first record (persisted `persisted: true`); tests assert first validation content + re-validation bytes unchanged + direct null-upgrade/immutability |
| C-P2-1 `Dockerfile.research` incomplete / no `.dockerignore` | P2 | **Fixed** | Same as B-N-P2-3 |
| C-P2-2 aux mismatch error codes inconsistent across approve/test/validate/inspect | P2 | **Fixed** | Same as B-N-P1-1/B-N-P2-1; `factor inspect` reports aux mismatch; CLI test covers test/validate/run/inspect/approve codes |

### Reviewer D — round 2

| Finding | Severity | Disposition | Fix / evidence |
|---|---|---|---|
| D-R2-P1 `metadata_hash` algorithm change broke pre-upgrade versions (working match false, test/run `E_FACTOR_VERSION_MISMATCH`, restore no fix, re-register conflict) | P1 | **Fixed** | scheme-1 `legacy_metadata_hash`/`legacy_effective_content_hash`; new records store `metadata_hash_version: 2` / `content_hash_version: 2`; `metadata_hash_matches` accepts current or legacy hash for unmarked records; `register_factor` accepts legacy content hash idempotently; `working_matches_version`/inspect/restore/approve/test/validate/run keep working; unit test simulates old-algorithm record; read-only probe on `/tmp/ql_accept_842_*` (no writes) shows current versions match (A 1.0.0, B 1.1.2, C all, D 1.0.1); docs/SDK migration note |
| D-P2-1 corrupt/truncated parquet raised uncaught `polars` error; manifest sha checked after parse | P2 | **Fixed** | `reproduce_factor` hashes/validates manifest before parsing; sha mismatch skips parse → structured `DIFFERENT`; corrupt bytes with matching sha → `saved_values_parquet_unreadable`/`parse_error` → `DIFFERENT`; corrupt meta → `MISSING_ARTIFACT`; tests |
| D-P2-2 prerelease version ordering (`2.0.0-rc1` as latest) | P2 | **Fixed** | `parse_version_key` orders numeric release tuples with prerelease before release (`2.0.0 > 2.0.0-rc1`); test extended |
| D-P2-3 manifest-tamper test failed standalone (fixture order dependence) | P2 | **Fixed** | `_ensure_base_study` ensures study exists inside preflight/manifest tests; standalone `-k` selection passes |
| D-P2-4 re-validation then identical backtest rerun on existing `research_id` → `E_SPEC_IMMUTABLE` | P2 | **Documented** (record reuse not implemented) | Documented in `CUSTOM_FACTOR_SDK.md` known limitations, workflow error codes and CORRECTIONS: latest validation record is pinned; re-validation changes the pinned reference → use a new `research_id` or reuse the existing study; existing study remains reproducible |
| D-P2-5 cache `research reproduce --mode cache_verification` raised `CompileError` for missing/corrupt external values | P2 | **Fixed** | registry wraps cache compile/execute failures and returns structured `MISSING_ARTIFACT`/`DIFFERENT`/`FAILED` with `reason`/`error_code` and `external_factor_reproduction`; test deletes/tampers frozen values |

### Honest unresolved limits after round 2

- Isolated container backend remains **UNAVAILABLE/unverified live** on this host;
  Dockerfile/dependency/`.dockerignore` and container RUNNING/cancel are structurally/
  unit tested only (fake-runtime test, no real container run).
- Legacy (pre-`f936a83`) version records remain compatible via the scheme-1 hash, but
  edits to the four fields scheme 1 did not hash (`direction`, `source_type`,
  `source_reference`, `author_type`) are not detected on legacy records until a new
  version is registered.
- Re-validating a version after a study was registered changes the latest pinned
  validation record; re-running an identical backtest on the same `research_id` fails
  `E_SPEC_IMMUTABLE` (documented; no identical-record reuse).
- Trusted subprocess is not an OS sandbox; approval is procedural; all 2016–2025 results
  remain EXPLORATORY with quality gate FAIL; acceptance artifacts were not regenerated.

## Independent review round 3 (402c07a) verification — PASS A–D

The same four independent reviewers re-reviewed the round-2 fixes on commit `402c07a`
(read-only; full reports in `docs/research/phase8_4_2/reviews/review_{a,b,c,d}_round3.md`
and rounds 1–2 alongside):

| Reviewer | Verdict | P0 | P1 | Non-blocking notes |
|---|---|---|---|---|
| A — correctness/statistics/look-ahead | **PASS** | 0 | 0 | REVIEW validation execution-count wording (fixed here to ~13); archived acceptance D JSON/MD tables stay pre-fix with added corrections caveats |
| B — security/isolation/resource/data protection | **PASS** | 0 | 0 | Legacy scheme-1 records cannot detect edits to the four un-hashed metadata fields until a new version; minor notes |
| C — Agent UX/Skills/CLI/Web | **PASS** | 0 | 0 | Cosmetic placeholders in one next_actions string (`<rid>/<fid>`) |
| D — assets/versioning/traceability/reproducibility | **PASS** | 0 | 0 | Legacy four-field edit detection; re-validation then identical backtest rerun yields documented E_SPEC_IMMUTABLE |

Round-3 verified: A-P1-R1 engine backtest quantile path (actual horizon/frequency, correct
note, non-overlapping levels, overlap warning, rendered excess-return definition); B-N-P1-1/
C-R2-P2 optional reference deletion non-blocking and consistent `E_FACTOR_CONTENT_MISMATCH`
for present-but-changed/extra aux files; C-R2-P1 first executed validation writes
`validation.json` exactly once (no null placeholder; legacy null upgraded once; immutable
thereafter); D-R2-P1 scheme-versioned metadata hash with legacy compatibility verified on
read-only copies of acceptance A/B/C/D workspaces and synthetic legacy records. Consumers
of this branch should still treat all 2016–2025 acceptance output as EXPLORATORY and
non-formal; the honest unresolved limits listed after round 2 remain unchanged.
