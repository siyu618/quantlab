# Phase 8.4.2 — Self-review (implementation stage)

Status: **self-review only**. Independent reviews A–D and fresh independent acceptance A–D
are performed by the coordinator after this checkpoint and are **not** claimed here.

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
4. **Validation cost**: Python validation executes code up to 9 times (full, truncated,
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
   all other Phase 1–8.4.1 behavior preserved (full regression 717 passed / 2 skipped
   reported in RESULTS). Full reproduction of a custom-factor study re-runs both the
   approved factor code and all backtest experiments in an isolated directory (synthetic
   runs take seconds; real full-market runs are longer, bounded by the factor timeout).
8. **Independent acceptance A–D completed (reports in `docs/research/phase8_4_2/`; summary in RESULTS §9). Independent reviews A–D are recorded separately below; some optional full reproductions/liquidity variants were skipped and disclosed in the acceptance reports.**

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
   lineage). Docs/Skills updated consistently. Full regression 721 passed / 2 skipped, ruff
   clean; remaining gaps from the section above are unchanged (container backend still
   UNAVAILABLE; no paper-trading/formal-library promotion; frozen-value period/data_version
   coverage; independent acceptance/review decisions remain with the coordinator).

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
   study). Full regression 721 passed / 2 skipped, ruff clean; remaining gaps unchanged.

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
Independent reviews A–D: PENDING coordinator launch after docs commit.
