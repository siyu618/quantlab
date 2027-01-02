# Phase 8.4.2 — Post-acceptance & independent-review corrections

This document records corrections made after independent acceptance A–D (run on
`e508243` / `7954fea`) and independent review rounds 1 (A–D at `a05d30b`) and 2 (A–D at
`218428c`). Acceptance
artifacts under `docs/research/phase8_4_2/` and the `/tmp/ql_accept_842_*` workspaces were
**not regenerated or deleted**; only explanatory corrections were added to the acceptance
reports and this document, and the platform/docs were fixed. All 2016–2025 results remain
EXPLORATORY with quality gate FAIL; negative results, skipped reproductions/variants,
superseded versions and failed attempts are preserved unchanged.

## 1. Platform findings from independent review round 1 (fixed on branch)

See `docs/PHASE8_4_2_REVIEW.md` §"Independent review round 1 (a05d30b) findings and fixes"
for the per-finding disposition. Summary of behavioural changes:

- **Validation cannot vacuously PASS** (A-P1-1): `compare_arrays` requires a minimum finite
  overlap (`min_overlap=10`) for `repeat_determinism`, `symbol_alignment`,
  `reference_comparison`, `truncation_check`, `future_data_perturbation`; sample slices and
  the duplicate sample are chosen from the factor's finite support; look-ahead cutoffs are
  finite-support-aware (finite values before and after) and a factor without a valid cutoff
  FAILs ("look-ahead invariance NOT verified"). All-NaN and midpoint-empty leaky factors are
  regression-tested.
- **Quantile horizon labelling** (A-P1-2): `quantile_analysis` takes `horizon_days` and
  `frequency`; notes/labels state the actual horizon (`<h>d forward returns`); when
  `horizon_days > signal_spacing_days` (e.g. 20d returns at weekly signals) level metrics
  (cumulative/annualized/Sharpe/MDD and `group_mean_period_return`) are computed on
  non-overlapping horizon-aligned periods, `group_mean_weekly_return` is `null`, and
  `overlap_warning`/`overlapping_forward_returns` flag that these are NOT weekly portfolio
  returns; the top-minus-bottom spread HAC t keeps the overlap-aware lag. Horizon == spacing
  (5d weekly) retains the historical weekly-portfolio semantics; equal horizon==spacing
  annualization is frequency-aware (weekly 52, otherwise `252/spacing`). Report tables now
  show `Mean period` and the note/overlap warning. Round-2 A-P1-R1 fix: the engine backtest
  report path (`executor.ensure_analytics`) now passes the spec `label_horizon` and weekly
  signal spacing too, so non-5d reports (e.g. acceptance D `horizon: 20`) label `20d
  forward returns`, null `group_mean_weekly_return`, use non-overlapping horizon-aligned
  level metrics and emit `overlap_warning`; the excess-return definition is rendered in
  report HTML/Markdown.
- **Execution lock ordering / PIT cleanup** (B-P1-1): the single-task lock is acquired
  before writing the PIT input slice; `input/*.npy` arrays are deleted on every exit path,
  including `E_EXECUTION_BUSY` (no slice written; `input_artifacts_cleaned: true`).
- **Optional reference is non-blocking** (C-P1-1): missing/unimplemented starter stub
  (`TODO: implement an independent reference calculation…`)/unapproved or unavailable
  reference execution is a non-blocking `reference_comparison` WARN; optional non-executed
  reference runs are excluded from `resource_limits`; expression factors with a workspace
  reference PASS validation; reuse (`import factor`, `importlib.import_module("factor")`,
  `exec`/`spec_from_file_location` on `factor.py`) or numerical mismatch still FAIL.
- **Immutable validation evidence** (C-P1-2 / D-P1-1): executed validations append an
  immutable `validation_records/val_<stamp>_<sha12>.json`; `validation.json` is the legacy
  copy of the first executed validation (round-2 C-R2-P1 fix: no null placeholder is
  written at registration and a legacy null placeholder is replaced exactly once) and any
  non-null `validation.json` is never overwritten; `metadata.json` keeps
  `latest_validation_record`/`validation_history`; blocked preflight
  (`APPROVAL_REQUIRED`/`UNAVAILABLE`) writes nothing and mutates no metadata/lifecycle;
  failing re-validation records `VALIDATING` with a failure reason (previous VALIDATED state
  superseded). Completed studies pinning `validation.json` keep verifying/reproducing after
  re-validation.
- **Container backend contract** (C-P1-3/4, B-P2-2): approval is required for Python code on
  every backend (fail-closed; unapproved container request returns `APPROVAL_REQUIRED`
  before backend selection; approved but unavailable returns `UNAVAILABLE` with install
  instructions). The command builder mounts the work dir read-only at `/code` and passes
  `--code /code/<file>`; test mode reuses the same hardened flags; RUNNING record/cancel
  support container runs; output dir is chmod 0777 for uid 65534; a minimal
  `docker/Dockerfile.research` is shipped (not prebuilt/live-verified; backend remains
  honestly `UNAVAILABLE` on this host and real container execution is not claimed).
  `UNAVAILABLE`/`APPROVAL_REQUIRED` validation results return status-specific
  `next_actions`.
- **Tool catalog / next_actions / restore** (C-P1-5/6/7, D-P2-2): 79 total agent tool
  descriptors (13 new in 8.4.2); `factor versions/diff/restore` and `research execution
  list` are CLI-only; expression `factor init` no longer suggests approval/reference edits;
  inline validation `next_actions` are runnable; `lab backtest run` error paths preserve
  code-specific `next_actions`; `factor restore` restores snapshotted `tests/*` files and
  reports `restored_files`/`workspace_tests_restored`.
- **Disclosure / docs hardening** (B-P2-1/4/5/6, C-P2-2/4/5, D-P2-1/5/6/7):
  `tmp_quota_not_enforced` disclosed (trusted backend has no directory quota); local
  username paths replaced with `$HOME`; metadata read paths use SQLite `mode=ro`
  (+ `immutable=1` when WAL absent/empty, `query_only=ON`) so pure reads do not create
  sidecars in `data/`; approval documented as procedural (not cryptographic); workspace
  tests/reference bound to the version snapshot at approval/execution
  (`E_FACTOR_CONTENT_MISMATCH`); semantic version ordering (`1.10.0 > 1.9.0`); validation
  check counts stated as 18 expression / 19 Python (critical flags now include `nan_inf`,
  `coverage`, `resource_limits`); `metadata_hash` includes direction/source_type/
  source_reference/author_type; idempotent study rerun ignores volatile
  `execution_time_seconds`; `factor run` result JSON includes run/experiment linkage;
  failed-validation lifecycle events are recorded with start time and failure reason;
  `REJECTED`/`ARCHIVED` documented as SDK-only (`append_lifecycle`).
- **Backtest resolution / reproduction integrity** (A-P2-4, D-P2-3/4): backtest resolution
  requires the latest validation record (PASS), validation period covering the backtest
  window, and a current Python approval covering version-snapshot auxiliary hashes;
  `MISSING_ARTIFACT` is never mapped to `NUMERICALLY_EQUIVALENT`; `FAILED`/
  `APPROVAL_REQUIRED` are never downgraded by `DIFFERENT`; missing/failed external
  artifacts return structured classifications instead of uncaught `CompileError`;
  `factor reproduce` verifies saved parquet sha vs `meta.values_sha256`, saved
  `window_start_row` and identity hashes (manifest mismatch → `DIFFERENT`, never
  `IDENTICAL`); expression full-reproduction method string is accurate.
- **Web** (C-P2-6): custom factor artifact paths are relativized under
  `artifacts/research/...` (no absolute local paths); execution `reason`/`warnings`/output
  tails are exposed and rendered in the custom panel.
- **Excess return definition** (A-P2-8): `excess_annualized_vs_ew` = `252 * mean(daily
  strategy return − daily EW return)` (arithmetic annualized mean daily active return, not
  the difference of annualized/CAGR returns); definition note added to `active_vs_ew` and
  report `excess_return.definition`.
- **Duplicate sampling heuristic** (A-P2-6): disclosed as a mean cross-sectional Spearman
  rank correlation across dates (fallback pooled) on a finite-rich sample (~160 rows × 30
  symbols), exact match max abs diff ≤ 1e-12, not a full-panel dedup; the duplicate check
  resamples from finite support and SKIPs with an explicit reason only if <10 finite values
  remain.

## 1a. Platform findings from independent review round 2 (fixed on branch)

Independent review round 2 (A–D at `218428c`) returned 0 P0 / 4 P1 / P2 residuals; all P1
and feasible P2 findings were fixed on this branch (per-finding disposition table in
`docs/PHASE8_4_2_REVIEW.md`). Behavioural changes:

- **Engine backtest report quantiles** (A-P1-R1): `engine/analytics.quantiles` accepts
  `horizon_days`/`frequency`/`signal_spacing_days`; `executor.ensure_analytics` passes
  `label_horizon`, weekly frequency and spacing 5. For acceptance D (`label_horizon: 20`)
  the previous report quantile block said "5d forward returns" and compounded overlapping
  20d forward returns at weekly signal dates; the D §6.3/§6.5 figures (Q1 cum 45.35×/46.90×
  etc.) are corrected in the Markdown as overlapping 20d forward-return statistics, NOT
  weekly portfolio returns (acceptance artifacts unchanged; see §2). Report JSON/MD/HTML
  render the actual horizon, non-overlapping level metrics, `overlap_warning` and the
  `excess_return.definition`.
- **Optional auxiliary files & consistent mismatch errors** (B-N-P1-1, C-R2-P2): absent
  optional workspace `tests/reference.py` / `tests/test_factor.py` are no longer treated
  as snapshot mismatches (deleting them does not block `factor test`/`run`/`validate`;
  validation reports a no-reference WARN). A present-but-changed or extra workspace
  tests/reference file yields `E_FACTOR_CONTENT_MISMATCH` consistently from
  `research execution approve`, `factor test`, `factor validate` (ephemeral
  `status=CONTENT_MISMATCH`, `persisted=false`, no validation record/lifecycle change),
  `factor run`, and `factor inspect` shows
  `working_files_match_registered_version=false` with `auxiliary_snapshot_mismatches`.
- **`validation.json` placeholder** (C-R2-P1): registration no longer writes a `null`
  placeholder; the first executed validation writes `validation.json` as the first
  immutable record (legacy null placeholders are replaced exactly once); non-null
  `validation.json` is never overwritten. Persisted validation record bodies carry
  `persisted: true`.
- **Legacy `metadata_hash` compatibility** (D-R2-P1): new version records store
  `metadata_hash_version: 2` / `content_hash_version: 2`; records without the marker are
  matched by either the scheme-2 hash or the legacy scheme-1 hash (which excluded
  direction/source_type/source_reference/author_type) and unchanged legacy content is
  accepted idempotently by `factor register`, so pre-upgrade immutable versions keep
  working for inspect/test/validate/run/restore/approve; legacy records do not detect
  edits to the four fields scheme 1 omitted until a new version is registered.
- **Late-tail look-ahead cutoffs** (A-P2-1): cutoff selection includes the last
  finite-support row with a finite value after it (in addition to midpoint and ~75%), so
  leaks activating in the final quarter are caught.
- **Container / packaging** (B-N-P2-3/4, C-P2-1): `docker/Dockerfile.research` installs
  `numpy polars pyyaml pytest` and copies only `pyproject.toml` + `src/quantlab`
  explicitly; `.dockerignore` excludes `data/`, `artifacts/`, `.venv/`, `.git/`,
  `web/node_modules` and local secrets; `quantlab.lab` exports are lazy so duckdb/pyarrow/
  web are not imported by the runner/test path; container test mode sets
  `PYTHONPATH=/work:/opt/quantlab/src`; RUNNING records store `container_name` and
  `container_runtime` and cancel uses the stored/detected runtime (never hardcoded
  docker); a monkeypatched podman fake-runtime test covers RUNNING/cancel.
- **Read-only metadata WAL edge** (B-N-P2-5): a non-empty `-wal` with an existing `-shm`
  is read directly `mode=ro` (`query_only=ON`, no new sidecar); a non-empty `-wal`
  residual *without* `-shm` is copied (DB + WAL, brief retry if an active writer
  checkpoints/removes the WAL mid-copy, then direct read-only fallback) into a private
  temp directory and read there, avoiding `-shm`/`-wal` sidecars in `data/` and working on
  a read-only data directory; clean-WAL reads keep `mode=ro&immutable=1`.
- **Reproduction robustness** (D-P2-1/3/4/5): `factor reproduce` verifies manifest sha and
  identity before parsing the parquet and wraps corrupt/truncated parquet as structured
  `DIFFERENT` (`saved_values_parquet_unreadable` / `parse_error`) and unreadable meta as
  `MISSING_ARTIFACT`; cache verification returns structured `MISSING_ARTIFACT`/`DIFFERENT`/
  `FAILED` for missing/tampered external artifacts; prerelease versions sort before their
  release (`2.0.0 > 2.0.0-rc1`); tests are order-independent standalone; re-validating a
  version then re-running an identical backtest on the existing `research_id` yields
  `E_SPEC_IMMUTABLE` (documented in SDK/workflow; use a new `research_id`).

## 2. Acceptance report corrections (artifacts unchanged)

- **`acceptance_B_residvol.md` §Reproducibility**: the sentence "recomputed values sha256
  `bc5e193f…` matches recorded values sha256 `False`" was a report-assembly typo. The
  recorded and recomputed values parquet sha256 are **identical**
  (`bc5e193fd71e6dc6fa84ccf2992ed4f0a24cd590cf1d765384d9b053ac473b37`);
  `identical=False` refers to the overall study classification
  `NUMERICALLY_EQUIVALENT` (not the factor-values sha comparison). Values max abs diff 0.0,
  0 mismatches. The only differing hash is the recomputed `.meta.json` (recomputation adds
  `recomputed_at`/`reproduced_from_run`/etc.). Sentence corrected in the Markdown.
- **`acceptance_D_novel.md` counts**: §7 "10 immutable records: 8 SUCCEEDED (7 backtest + 2
  factor runs)" is corrected to **9 SUCCEEDED** (7 backtest + 2 factor runs) + 1 FAILED; §7
  "39 `record.json` files" is corrected to **40** (38 SUCCEEDED + 2 FAILED). See
  `docs/research/phase8_4_2/acceptance_D_novel.md` corrected lines and notes.
- **`acceptance_D_novel.md` h20 quantile caveat / RESULTS §9**: the D primary run is
  horizon 20 at weekly signal dates. The pre-fix platform's quantile block hard-coded a
  "5d forward returns" note and compounded overlapping 20d forward returns at weekly signal
  dates, so the reported Q1 cumulative 42.80× vs Q5 1.70×, annualized 47.35%, Sharpe 1.007
  and "mean weekly +0.5747%" are **overlapping 20-day forward-return statistics, NOT weekly
  portfolio returns** (the executable primary study is −27.65%). The Q1−Q5 spread direction
  and overlap-aware HAC t (2.87) are unaffected. The corrected platform labels the actual
  horizon, uses non-overlapping horizon-aligned period metrics, nulls
  `group_mean_weekly_return` for mismatched horizons and adds an `overlap_warning`; the
  same caveat applies to B's h20 factor-run artifacts (B's report already noted
  overlap manually). **Round-2 addition:** the engine backtest-report quantile blocks in
  D §6.3 (neutralised `signal_neutralized`: Q1 cum 45.35× vs Q10 0.06×, Q1−Q10 mean
  weekly 0.007741, HAC t 4.172) and §6.5 (raw: Q1 cum 46.90× vs Q10 0.02×, Q1−Q10 mean
  weekly 0.007936, HAC t 3.221) were also produced by the pre-fix engine report path
  (which omitted label horizon/frequency) and are overlapping **20-day** forward-return
  statistics at weekly signal dates, **NOT weekly portfolio returns** (executable primary
  −27.65%, raw −61.49%); those sections now carry explicit caveats. Corrected platform
  output labels `20d forward returns`, nulls `group_mean_weekly_return`, computes
  non-overlapping horizon-aligned levels and adds `overlap_warning`. Accepted artifacts
  were not regenerated.
- **`acceptance_C_beta.md`** (discarded wrong-id attempt): the killed wrong-id attempt
  `ql_accept_842_c_down` left a stale `RUNNING` row in `phase4_1/engine.sqlite`
  (`version 1`, no `runs` row), an empty study directory
  `research/phase4_1/ql_accept_842_c_down` and no FAILED lab experiment record (its partial
  scaffold was moved to `phase2/backtest/discarded_study_ql_accept_842_c_down`). It
  produced no result and is excluded from all counts; `research status` for that id would
  report `RUNNING`. This disclosure was added to the C report.
- **`acceptance_C_beta.md` / `acceptance_D_novel.md` validation counts**: "18 checks" is
  corrected to **19 Python checks** (18 PASS/1 WARN) — the reporting typo; acceptance B
  already correctly said 19-check.
- **Pre-/post-fix `[code=...]` wording (RESULTS §8 item 3 / `acceptance_D_novel.md`
  §6.6.3)**: the retained FAILED experiment record from the pre-fix immutable-spec attempt
  contains `RegistryError: research 'ql_accept_842_d' already registered with different
  content (v1); …` **without** `[code=E_SPEC_IMMUTABLE]`; the `[code=E_SPEC_IMMUTABLE]`
  tag was added by the P1b fix `5e78ce3`. RESULTS §8 wording now clarifies that it describes
  the post-fix behavior.
- **"Skills/CLI only" wording (RESULTS §9 / final answers)**: clarified to "Skills/CLI +
  disclosed docs/example configs, no platform `src/quantlab` source reads" — acceptance A/B
  reports disclose reading docs/example configs (e.g. `FACTOR_LIBRARY.md`,
  `PHASE8_4_2_RESULTS.md`, `AGENT_TOOL_CATALOG.md`); the zero platform-source-reads claim
  remains supported.
- **Base-commit nuance**: worktrees were based on `e508243`; Phase-1 work ran on `7954fea`
  and switched to `e508243` after the platform fix (`5e78ce3` landed after acceptance). D's
  primary variation shared baseline `config_hash d6d1ddb467d8e71f` on `e508243` (pre-fix
  no-op) and is disclosed as not a true unneutralised test; `5e78ce3` fixed generic
  `transformations` overrides.
- **Acceptance C/D historical defect notes**: "known no-op defect in e508243" / "Do not use
  `transformations` overrides on e508243" are point-in-time notes; the defect was fixed on
  `5e78ce3` (generic transformation variant overrides), verified in
  `test_transformations_override_variation_removes_neutralization_generically`.
- **Validation evidence overwrite (platform, pre-fix)**: acceptance A/B/D re-validated
  immutable versions in place; the pre-fix platform overwrote `versions/<ver>/validation.json`
  on each validation (no study had yet pinned it), so the earlier validation artifact for
  D 1.0.0 exists only in D's external `/tmp` copy. The platform now keeps `validation.json`
  immutable (first record) and appends `validation_records/`.
- **Dockerfile instruction**: the previously referenced `docker/Dockerfile.research` did not
  exist; a minimal Dockerfile is now shipped (not prebuilt/live-verified). Container backend
  remains `UNAVAILABLE` on this host.

## 3. Documentation/status corrections

- Validation check counts: 18 checks for expression factors, 19 for Python factors (adds
  advisory `static_safety_scan`); `critical` flags now mark all blocking checks
  (`nan_inf`, `coverage`, `resource_limits` included).
- Agent tool catalog: 79 total descriptors, **13** added in Phase 8.4.2 (`factor_init`,
  `factor_register`, `factor_test`, `factor_validate`, `factor_run`, `factor_inspect`,
  `factor_reproduce`, `research_workspace_create`, `research_workspace_inspect`,
  `research_execution_backends`, `research_execution_approve`,
  `research_execution_status`, `research_execution_cancel`); CLI-only:
  `factor versions/diff/restore`, `research execution list`. `CLAUDE.md`'s "23 additional
  descriptors" refers to Phase 8.4.1's count, not 8.4.2.
- Stale test counts/status headers fixed: duplicate 12/13 row removed, 717→721→final
  full-suite count in REVIEW/RESULTS, pending-acceptance/pending-review status replaced by
  completed acceptance + review round 1 results and current honest limits.
- README/CLAUDE/AGENTS Phase 8.4.2 sections updated to the corrected counts, review-fix
  status and this corrections document; private local paths removed from tracked docs.

## 4. Unresolved honest limits (unchanged)

- Isolated container backend: **UNAVAILABLE** on this host; command builder/test mode/
  Dockerfile are structurally tested only; real container execution, network-blocked,
  unmounted-data and read-only-mount behavior remain unverified until an operator enables a
  runtime + builds the image.
- Trusted subprocess is **NOT an OS sandbox**; approval is procedural (not cryptographic);
  `tmp_mb` quota is container-only; filesystem/network isolation not enforced.
- Custom factors never auto-enter paper trading or the formal strategy library.
- Validation checks cannot alone prove absence of look-ahead; duplicate detection is a
  sampled heuristic; static scan is advisory.
- All 2016–2025 acceptance results are EXPLORATORY; quality gate FAIL (survivorship /
  delisting); skipped full reproductions/variants remain disclosed.
- Legacy (pre-`f936a83`) version records remain compatible via the scheme-1 hash, but
  edits to `direction`/`source_type`/`source_reference`/`author_type` on such records are
  not detected until a new version is registered. Re-validating a version after a study
  was registered changes the latest pinned validation record, so re-running the identical
  backtest command under the same `research_id` fails `E_SPEC_IMMUTABLE` (existing study
  remains reproducible; use a new `research_id`); identical-validation record reuse is not
  implemented. Container execution/live isolation remains unverified on this host (Docker
  daemon/Podman VM absent); Dockerfile/dependency/.dockerignore and cancel runtime are
  structurally/unit tested only.
