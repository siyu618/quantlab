# Phase 8.4.2 Independent Review D — Experiment Assets, Versioning, Traceability, Reproducibility

- **Reviewer role:** independent reviewer D (no development context)
- **Worktree:** `<worktree>/phase8-4-2-review-d` (branch `phase8-4-2-review-d` @ `a05d30bd00746efc6344f353bb225ca0c788d4b2`; base `9b415916`, 5 branch commits)
- **Date:** 2027-01-02
- **Scope:** immutable factor version snapshots/content hashes/dependency versions, lifecycle, diff/restore, runs/values/meta/validation hashes, append-only reproduction records; backtest study workspace/config/spec registry immutability, experiment records and lineage; reproduction machinery (`factor reproduce`, study `cache_verification`/`full`); P1b fixes (preflight read-only, transformations override); acceptance A–D traceability vs evidence JSONs/reports/`/tmp` artifacts; verification of RESULTS §9, REVIEW, docs and Skills claims in code.
- **Read-only guarantee:** no repository, acceptance, production data or formal DB file was modified. All synthetic experiments were run in `/tmp/qr_842_d/` with synthetic TEST DATA only (`tests/phase41_helpers.py` fixtures).
- **Worktree state after review:** `git status --porcelain` empty; HEAD unchanged `a05d30b`.

## VERDICT: **FIX REQUIRED** (1 P1, 10 P2; no P0)

All acceptance A–D headline numbers, hashes, reproduction classifications, disclosures and negative results were verified against the retained evidence and match. The P1 is a generic reproducibility defect: the platform's own `factor validate` overwrites the mutable `versions/<ver>/validation.json` that completed study specs pin by `validation_evidence_sha256`, breaking study `cache_verification` and `full` reproduction.

---

## Findings

### P1-1 — Re-validating an immutable factor version overwrites `validation.json` and breaks reproduction of already-built studies (`E_EXTERNAL_FACTOR_PROVENANCE` "file modified after spec creation")

- **Where:**
  - `src/quantlab/lab/custom_factor.py:770-782` — `write_version_file()` overwrites any existing version artifact (no `overwrite=False`).
  - `src/quantlab/lab/factor_validation.py:1182-1184` — every `validate_factor()` call writes `validation.json` for the resolved version (no immutability guard, no version/run-scoped file name).
  - `src/quantlab/lab/custom_factor_backtest.py:201,267-268` — backtest specs pin `validation_evidence_path` (the version's single `validation.json`) and `validation_evidence_sha256`.
  - `src/quantlab/engine/external_factors.py:217-231` — `verify_validation_evidence()` rejects any byte change with `E_EXTERNAL_FACTOR_PROVENANCE: external factor validation evidence sha256 mismatch (file modified after spec creation)`.
  - Docs conflict: `docs/CUSTOM_FACTOR_SDK.md:29` calls `validation.json` "latest validation result (artifact)" (mutable) while `docs/CUSTOM_FACTOR_SDK.md:256-259` / `docs/RESEARCH_ISOLATION.md:103` promise immutable, sha256-verified validation evidence; `skills/custom-factor-development/references/workflow.md:84-90` recovery says "re-run factor run/validate; do not modify frozen artifacts" (which itself triggers the mismatch).
- **Concrete failure scenario (reproduced):**
  1. Validate factor version `v1.0.0`, run `factor run`, and build a `lab backtest run --custom-factor` study `S` (spec pins `validation_evidence_sha256 = H1`). `cache_verification` → `IDENTICAL`.
  2. Re-run the supported command `quantlab factor validate --research-id <rid> --factor-id <fid> --version 1.0.0 --start <other-window> --end <end>` (e.g., different date range or a routine re-run; nothing in CLI forbids it — `src/quantlab/lab/cli_custom.py:762-772`). Validation still PASSes, but `validation.json` bytes change (`validated_at`, `elapsed_seconds`, `executions`), so its sha becomes `H2 != H1`.
  3. `research reproduce --id S --mode cache_verification` and `--mode full` now both raise `CompileError E_EXTERNAL_FACTOR_PROVENANCE: external factor validation evidence sha256 mismatch (file modified after spec creation)`. The immutable study can no longer be reproduced by the platform; the error falsely implies tampering.
  - Observed in `/tmp/qr_842_d` synthetic run: `validation.json` sha `9bb2a8de…` (30555 B) → `94b6f0a5…` after re-validation (PASS 18/1 WARN on 2024-06-01..2024-12-31); before → `cache_verification IDENTICAL`; after → both `cache_verification` and `full` raised `CompileError E_EXTERNAL_FACTOR_PROVENANCE ... "file modified after spec creation"`.
- **Real acceptance evidence of the same root cause:** acceptance D validated immutable `signed_amount_imbalance_20@1.0.0` on `7954fea` (`exec_20270102012819_92a01362..exec_20270102012845_0a7a2348`, `acceptance_D_novel.md:89-92`) and then re-validated the same version on `e508243`; the version dir now contains only the post-fix `validation.json` (`validated_at 2027-01-01T19:16:28Z`, executions `exec_20270102031802_*`; sha `6ba2ec7f…`), so the earlier immutable-version validation artifact exists only in D's external copy. Same overwrite happened for A (lifecycle `VALIDATING 17:28:46` → `VALIDATED 19:16:06`, single validation.json) and B's `1.0.0`/`1.1.0`. No acceptance study had been built before re-validation, so acceptance results were unaffected.
- **Related facet:** if re-validation FAILs after a study exists, `_update_version_validation` (`factor_validation.py:1199-1217`) sets `metadata.json:validation_status="FAIL"` but lifecycle remains `VALIDATED`/`RESEARCHED` (no transition is recorded because `current` is not `DRAFT`), and `validation.json` is still overwritten — the historical PASS evidence is lost.
- **Suggested fix direction:** make validation evidence immutable/append-only (e.g., write content-addressed or per-validation-stamp `validation_<sha|stamp>.json` / append-only `validations.json` with a `latest_validation` pointer in `metadata.json`; keep `validation.json` as a symlink/copy only if content-addressed), and have external refs/spec lineage pin the immutable record (and optionally its range/params). At minimum refuse overwriting validation evidence once any study/run references it, or write a new file and update the pointer.

---

### P2-1 — Lexicographic version ordering mis-resolves the “latest” version (e.g. `1.9.0` chosen over `1.10.0`)

- **Where:** `src/quantlab/lab/custom_factor.py:517-531` (`list_versions` sorts directory names as strings), `:538-553` (`resolve_version` returns `records[-1]` when `version=None`); consumers: `src/quantlab/lab/custom_factor_tools.py:517-520` (`working_matches_latest`), `:1192-1207` (`reproduce_factor` scans reversed candidates), `custom_factor.py:956` (`inspect_factor` default), `custom_factor_tools.py:853-861` (`run_custom_factor` default), `factor_validation.py` default, `cli_custom.py` default `--version`.
- **Concrete scenario (reproduced):** register versions `1.9.0`, `1.10.0`, `1.2.0` (semver latest = `1.10.0`; most recently registered = `1.2.0`). `list_versions` returns `['1.10.0', '1.2.0', '1.9.0']` and `resolve_version(store, rid, fid)` returns **`1.9.0`**. Any command without `--version` then silently runs/validates/inspects/reproduces the wrong version; `factor versions` reports `working_matches_latest` against `1.9.0`. Only affects version labels whose lexicographic order differs from numeric/registration order (acceptance used `1.0.x`/`1.1.x`, so unaffected).
- **Suggested fix:** sort versions by registration time or parsed numeric tuple (major, minor, patch, prerelease), and define “latest” explicitly.

### P2-2 — `factor restore` restores only `factor.py` + `metadata.yaml`, not the snapshotted `tests/`/reference files

- **Where:** `src/quantlab/lab/custom_factor.py:693-700` snapshots `tests/test_factor.py` and `tests/reference.py` into `versions/<ver>/tests/` at registration; `:839-861` `restore_version()` writes back only `factor.py` and `metadata.yaml`.
- **Concrete scenario (reproduced):** register `1.0.0` with tests A + reference A, then `2.0.0` with tests B + reference B. `factor restore --version 1.0.0` restores `factor.py`/`metadata.yaml` to 1.0.0 but workspace `tests/test_factor.py` and `tests/reference.py` remain version B (verified). Subsequent `factor test --version 1.0.0` fails approval aux-hash matching (approval for 1.0.0 bound to tests A) or, if re-approved against current tests, tests old code with newer tests — the stored 1.0.0 test/reference snapshot is never used. Docs/Skills say restore "restores the working files from the registered snapshot" (`skills/custom-factor-development/references/workflow.md:60-62`, `references/sdk.md` Immutability section).
- **Suggested fix:** restore (or explicitly report as not-restored) the snapshotted `tests/` auxiliary files; at minimum document that only code/metadata are restored and require manual test restoration before testing an older version.

### P2-3 — Missing external values/meta in study reproduction: uncaught `CompileError`, and `prepare_full_reproduction` mis-maps `MISSING_ARTIFACT` → `NUMERICALLY_EQUIVALENT`; mixed factor classifications lose `FAILED`

- **Where:**
  - `src/quantlab/lab/custom_factor_backtest.py:415-420` — `overall` maps `cls in ("NUMERICALLY_EQUIVALENT","MISSING_ARTIFACT")` to `NUMERICALLY_EQUIVALENT` (wrong: a missing frozen artifact is not numerically equivalent).
  - `src/quantlab/lab/custom_factor_backtest.py:417-420` — `overall = "FAILED" if overall == "IDENTICAL" and cls in ("FAILED","APPROVAL_REQUIRED") else "DIFFERENT"` means a hard `FAILED`/`APPROVAL_REQUIRED` factor after a `DIFFERENT` factor is downgraded to `DIFFERENT` (and a `DIFFERENT` after `FAILED` overwrites `FAILED`), so mixed results lose the stronger classification.
  - `src/quantlab/engine/registry.py:733-759` — `_reproduce_research_impl(mode="full")` calls `prepare_full_reproduction`, then `compile_spec_v2(spec_to_run, store=iso_store)` outside the try/except. `reproduce_factor` returns `MISSING_ARTIFACT` (`custom_factor_tools.py:1305,1387-1389`) without recomputed values; `spec_to_run` still points at the missing path; compile raises `CompileError E_EXTERNAL_FACTOR_PROVENANCE` and propagates out of `reproduce_research`.
- **Concrete scenario (reproduced):** delete `versions/<ver>/values/<run>.parquet` (or `.meta.json`) of a factor used by a completed study, then run `research reproduce --id <study> --mode full`. Observed: `CompileError: E_EXTERNAL_FACTOR_PROVENANCE external factor values file missing: ...` (no structured classification, no `external_factor_reproduction` report; `prepare_full_reproduction` internally had classified that feature `MISSING_ARTIFACT` but overall `NUMERICALLY_EQUIVALENT`). With tampered (not missing) values the same path cleanly returns `classification="DIFFERENT"` + `external_factor_reproduction` details.
- **Suggested fix:** map `MISSING_ARTIFACT` to `MISSING_ARTIFACT`/`FAILED` (never `NUMERICALLY_EQUIVALENT`), propagate `FAILED`/`APPROVAL_REQUIRED` over `DIFFERENT`, and return a structured missing/failed result (or wrap compile errors into a FAILED/MISSING_ARTIFACT classification with `external_factor_reproduction`) instead of propagating an exception.

### P2-4 — `factor reproduce` does not verify the saved values manifest: tampered `meta.values_sha256` still classifies `IDENTICAL` (and `window_start_row` prefix is skipped)

- **Where:** `src/quantlab/lab/custom_factor_tools.py:1305-1343` loads saved parquet/meta and compares dense content to recomputed values, but never checks `saved_meta["values_sha256"] == sha256(parquet)` or that `saved_meta` matches its recorded hash (the parquet content is compared, the manifest hash is not). Comparison starts at `ws_row = int(saved_meta.get("window_start_row") or 0)` (`:1323-1325`), so a tampered/moved prefix would be ignored.
- **Concrete scenario (reproduced):** set `values_meta["values_sha256"] = "0"*64` (leaving parquet intact) → `factor reproduce` returns `classification="IDENTICAL"`; engine `cache_verification`/`full` correctly reject the same state with `E_EXTERNAL_FACTOR_PROVENANCE` (`external_factors.py:287-294,324-329`). If both meta `window_start_row` and prefix values were altered without updating hashes, `factor reproduce` would still report `IDENTICAL` (manual tamper scenario; engine hash check catches it only if hashes not updated).
- **Suggested fix:** before comparison, verify saved parquet sha against `saved_meta["values_sha256"]` (and `sha256(meta)` against the lineage/`values_meta_sha256` when available), and classify manifest mismatch as `MISSING_ARTIFACT`/`DIFFERENT`/invalid instead of `IDENTICAL`.

### P2-5 — Re-running an identical registered study reports `COMPLETED` but ingests 0 experiments with immutable-conflict warnings

- **Where:** `src/quantlab/lab/experiment_tools.py:494-507` derives deterministic experiment IDs (`<study>__<name>`), `:563` puts study `execution_time_seconds` into the record; `src/quantlab/lab/workspace.py:246-258` fingerprint excludes only `created_at/started_at/finished_at/updated_at/fields_missing` (not `execution_time_seconds`/`warnings`). `import_study_experiments` catches the per-record `ValueError` and returns `imported=0` + errors (`experiment_tools.py:587-600`), surfaced as warnings by `backtest_tools.py:244-272`.
- **Concrete scenario (reproduced):** run `run_backtest(..., research_id="rerun_study")` twice with identical spec/params. First: `COMPLETED`, `ingested_experiments=1`, record `rerun_study__baseline` (`execution_time_seconds=0.503`). Second: `COMPLETED`, `ingested_experiments=0`, `experiment_ingestion` warnings `completed/immutable experiment 'rerun_study__baseline' already exists with different content ...`; lab archive still has only the first record while `run_summary.json`/report were rewritten. Immutability is preserved (no overwrite), but an idempotent rerun produces error-looking warnings instead of cleanly reusing the existing immutable record.
- **Suggested fix:** treat records differing only in volatile run metrics (`execution_time_seconds`, study-level warnings/elapsed) as identical during ingestion, or make reruns of a COMPLETED identical spec return the existing experiment records without re-ingestion attempts.

### P2-6 — Saved factor-run result artifact lacks run/experiment linkage and lifecycle warning

- **Where:** `src/quantlab/lab/custom_factor_tools.py:1000-1001` writes `metrics/factor_<fid>_<ver>_<stamp>.json` (`result_path`, referenced by the experiment record's artifacts and `runs.json`) **before** adding `experiment_id`/`run_id` (`:1096-1098`), `lifecycle_updated_to_researched` (`:1098`), `artifacts`/`next_actions` (`:1099-1114`) and the lifecycle-not-advanced warning appended at `:1093-1095`.
- **Evidence:** acceptance A saved result `metrics/factor_amihud_illiq_20_1.0.0_20270101T191641161028Z.json` keys contain no `experiment_id`, `run_id`, `lifecycle_updated_to_researched`, `artifacts` or `next_actions`; `lifecycle_updated_to_researched` is also `None` in that artifact while the CLI JSON says `true`. The persisted artifact is therefore not self-describing; linkage must be reconstructed from `runs.json`/the experiment record.
- **Suggested fix:** build the final result dict (including `experiment_id`, `run_id`, `lifecycle_updated_to_researched`, warnings, artifacts, next_actions) before writing the result artifact, or write a final update after those fields are set.

### P2-7 — Lifecycle event bugs (failed-validation reason/branch unreachable; VALIDATING timestamp is end-time) and documented `REJECTED`/`ARCHIVED` states have no CLI/API path

- **Where:**
  - `src/quantlab/lab/factor_validation.py:1211-1217`: `VALIDATING` is appended only after validation completes (`append_lifecycle(..., "VALIDATING", reason="validation started")` at the end), then `elif not passed and current == "DRAFT"` is unreachable because `current` was just set to `"VALIDATING"` on the preceding line. So a FAILing validation on a DRAFT version records `VALIDATING` with reason `"validation started"` and never records a failure reason; a FAILing re-validation on an already `VALIDATED`/`RESEARCHED` version appends no lifecycle event at all while `metadata.json:validation_status` flips to `FAIL` (see P1-1).
  - Acceptance lifecycle timelines confirm the misleading timestamp: B `1.0.2` `VALIDATING 2027-01-01T19:18:30` and `VALIDATED 2027-01-01T19:18:30` (validation elapsed 68.472 s); D `1.0.1` `VALIDATING`/`VALIDATED` both `19:18:34` (elapsed 44.857 s).
  - `src/quantlab/lab/custom_factor.py:63` defines `REJECTED`/`ARCHIVED`; no CLI command or wrapper calls `append_lifecycle(..., "REJECTED"|"ARCHIVED")` (grep across `src/quantlab` finds only the constant). Docs/Skills state `(+ explicit REJECTED / ARCHIVED)` (`docs/CUSTOM_FACTOR_SDK.md:209-212`, `docs/PHASE8_4_2_DESIGN.md:163`, `skills/custom-factor-development/SKILL.md:153`), so an agent following the Skills has no command to mark a factor rejected/archived.
- **Suggested fix:** record `VALIDATING` at validation start (or name the event "validated/failed" accurately), make the failure branch reachable and record `validation_status=FAIL` transitions; either add an explicit lifecycle command/API (`factor reject|archive --version`) or document states as SDK-only.

### P2-8 — `docs/research/phase8_4_2/acceptance_B_residvol.md:224` contains a false/self-contradictory sha claim

- **Where:** `acceptance_B_residvol.md:224`: "recomputed values sha256 `bc5e193f…` matches recorded values sha256 `False`."
- **Evidence:** acceptance B JSON and retained artifacts show recorded `values_sha256` (`/tmp/ql_accept_842_B/research/ql_accept_842_b/factors/mm_resid_vol/versions/1.0.2/values/factor_mm_resid_vol_1.0.2_weekly_20270101T191924629990Z.meta.json` and the `runs.json` entry) = `bc5e193fd71e6dc6fa84ccf2992ed4f0a24cd590cf1d765384d9b053ac473b37`, **identical** to `recomputed_values.values_sha256` in `reproduction_summary.study_full.ql_accept_842_b.reproduce.external_factor_reproduction.features[0]`. What actually differs is the recomputed `.meta.json` sha (`4377fbb1…` vs recorded `c1a12894…`, because recomputed meta adds `recomputed_at`/`reproduced_from_run`/etc.); the markdown sentence appears to have mislabeled the meta-hash comparison as "values". RESULTS §9 row B ("external factor IDENTICAL, values/metrics diff 0.0") agrees with the evidence, not with this sentence.
- **Suggested fix:** correct the sentence to "values sha256 identical (`bc5e193f…`); recomputed values-meta sha differs because recomputation fields were added".

### P2-9 — `docs/research/phase8_4_2/acceptance_D_novel.md` record/count inaccuracies

- **Where:** `acceptance_D_novel.md:231`: "10 immutable records: 8 SUCCEEDED (`…baseline`, `…raw_unneutralized`, `…portfolio_top_n_20`, `…portfolio_top_n_50`, `…portfolio_rebalance_monthly`, `…costs_cost_multiplier_0_0`, `…costs_cost_multiplier_2_0`, plus factor runs 1.0.1 and 1.0.0) and 1 FAILED".
- **Evidence:** `/tmp/ql_accept_842_D/research/ql_accept_842_d/experiments/` contains 10 files: 9 SUCCEEDED (7 backtest + 2 factor runs) + 1 FAILED; the sentence lists 9 SUCCEEDED items but labels them "8 SUCCEEDED".
- **Where:** `acceptance_D_novel.md:234`: "39 `record.json` files under `research/ql_accept_842_d/execution/`".
- **Evidence:** actual count is **40** files (38 SUCCEEDED + 2 FAILED test executions; max peak 994.34 MB). Also the retained pre-fix failed record `ql_accept_842_d_sai20_neutralize_51e9d929f8` has error text `RegistryError: research 'ql_accept_842_d' already registered with different content (v1); …` without `[code=E_SPEC_IMMUTABLE]`, whereas RESULTS §8 item 3 (`RESULTS.md:461-466`) says the failed attempt error includes `[code=E_SPEC_IMMUTABLE]` (that tag was added by the P1b fix `5e78ce3`; the retained D record predates it). The RESULTS wording should clarify it describes post-fix behavior.
- **Suggested fix:** correct the counts and clarify pre-/post-fix wording.

### P2-10 — Acceptance C discarded wrong-id attempt left a stale `RUNNING` registry row and empty study dir not disclosed in the report

- **Where:** `acceptance_C_beta.md:351` and `acceptance_C_beta.json` `governance.manual_interventions` say the wrong-id attempt `ql_accept_842_c_down` was killed and its "partial scaffold only, no experiments" moved to `phase2/backtest/discarded_study_ql_accept_842_c_down`.
- **Evidence:** `/tmp/ql_accept_842_C2/research/phase4_1/engine.sqlite` still contains `('ql_accept_842_c_down', version 1, status 'RUNNING', spec_hash 'ae86738038cfe1c5', plan_hash '8d297eb6f4ff6e39')`; there is no `runs` row for it; `/tmp/ql_accept_842_C2/research/phase4_1/ql_accept_842_c_down` remains as an empty directory; there is no FAILED lab experiment record for this interrupted attempt (unlike the normal failure path) and the discarded workspace `manifest.json` has `experiments: []`. `research status --id ql_accept_842_c_down` (with the same artifacts dir) will report `status: RUNNING` indefinitely.
- **Suggested fix:** disclose the registry residue explicitly (or mark interrupted registry rows BLOCKED/INCOMPLETE on next open/status), and consider recording an explicit FAILED experiment record for killed/abandoned runs; the acceptance report's "partial scaffold only" statement should mention the registered RUNNING row.

---

## Verified as correct / no findings

### Code / tests
- **P1b immutable-spec preflight** (`engine/registry.py:134-200`, `lab/backtest_tools.py:488-514`): independent deeper check (expression path and config-file path) confirmed on conflict `E_SPEC_IMMUTABLE`:
  - `configs/spec_v2.yaml` bytes, **inode** and mtime unchanged;
  - `report.json/.md/.html`, `experiments.json`, `run_summary.json` bytes unchanged;
  - `engine.sqlite` `research_versions`/`runs` rows unchanged, **file sha256 and mtime unchanged**;
  - prior completed experiment record bytes unchanged; only one new `FAILED` record appended (`RegistryError ... already registered with different content`; post-fix adds `[code=E_SPEC_IMMUTABLE]`), workspace `manifest.json` adds the failed id (expected);
  - direct `preflight_register_spec()` is read-only (no rows/mtime change);
  - `--dry-run` creates zero files under the temp artifacts dir (side-effect free, `backtest_tools.py:421-444`).
- **Transformations override variation** (`engine/expander.py:101-208`, `compiler.py:123-167`, `executor.py:1065-1259,1354-1380`, `report.py:353-368,416`):
  - expression study with baseline `cap+industry` and variations `raw_unneutralized {"transformations": []}`, `cap_only` (output renamed → correctly remapped to raw signal per documented rule), nested portfolio/cost override: 4 distinct experiment ids and 4 distinct `config_hash` values; baseline metrics equal a baseline-only study exactly;
  - **`raw_unneutralized` metrics and `nav_values` are exactly equal to a separate study run with `neutralize=[]`** (true unneutralized implementation, not merely “different”); same verified for a **custom-factor** study (`raw` variant metrics/nav/config_hash `72d4fe5d5886d2b6` equal a separate `neutralize=[]` custom-factor study; cache `IDENTICAL` 14/0; full `NUMERICALLY_EQUIVALENT`, external factor `IDENTICAL`, 0 diffs);
  - report `experiment_design.experiments`, `experiments.json`, and immutable lab records carry `config_hash`, `portfolio_config_hash`, `effective_spec_hash`, `effective_transformations`, `effective_signal_feature`, `overrides`; full-reproduction report config hashes equal baseline.
- **Full reproduction isolation** (`engine/registry.py:714-796`): deep file-hash snapshot before/after `research reproduce --mode full` on a custom-factor study in `/tmp/qr_842_d/env3`: zero study files added/removed/changed, zero lineage artifact changes, `engine.sqlite` sha unchanged, factor `runs.json` and `reproductions.json` unchanged (`record_reproduction=False`); only append-only reproduction evidence JSON and one new audit `factor_run` execution record in the factor workspace. `--mode report` → `IDENTICAL`; `--mode cache_verification` → `IDENTICAL` (no factor code execution); missing approval → `FAILED` with feature `APPROVAL_REQUIRED`/`E_APPROVAL_REQUIRED`; tampered values parquet → `factor reproduce DIFFERENT` (1 mismatch), cache/full reject `E_EXTERNAL_FACTOR_PROVENANCE`, full returns `DIFFERENT` with details; tampered validation evidence → cache rejects `E_EXTERNAL_FACTOR_PROVENANCE`; tampered values-meta sha → engine rejects.
- **Version hashes/immutability**: A/B/C/D metadata/code/content hashes recomputed from `metadata.yaml` + snapshot `factor.py` match registered records; snapshot `factor.py` mode `0444`; same version with different code → `E_FACTOR_VERSION_CONFLICT`; descriptive-only change keeps same content hash (documented `metadata_hash` scope, `docs/CUSTOM_FACTOR_SDK.md:65-73`); `diff_versions` `1.9.0→1.10.0` reports code/expression field diffs (though ordering bug P2-1); D's `1.0.0→1.0.1` diff is version-label + test-assertion only (compute unchanged), as reported.
- **Experiment immutability/lineage**: completed backtest/factor records refused overwrite (`workspace.py:246-258`); acceptance A/D/C records carry `factor_id/version/research_id/run_id/code_hash/content_hash/metadata_hash/values_sha256/validation warnings/duplicate evidence` and provenance; D failed record retains factor hashes/run id/values sha; A duplicate disclosure (`amihud_20`, rank 1.0, non-blocking WARN) propagated to validation.json, spec, report, external provenance and lab records; B duplicate (`volatility_60` rank 0.9571) likewise.
- **Targeted tests run (all pass):**
  - `.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py -q -k "rejected_immutable_spec or transformations_override"` → **2 passed** (29.4 s)
  - `.venv/bin/pytest tests/unit/test_phase8_4_2_custom_factors.py -q -k "version_lifecycle or cache_pollution or test_mode_stages"` → **3 passed** (9.3 s)
  - `.venv/bin/pytest tests/integration/test_phase8_4_2_cli.py -q -k "custom_factor_end_to_end or portfolio_backtest_report_reproduce"` → **2 passed** (17.5 s)
- **P1 fixes e508243**: test-mode reference staging present (`research_execution.py:908-924,1058-1070`), aux hashes cover test + reference in `factor test` and `find_approval`; duplicate policy non-blocking WARN with evidence (`factor_validation.py`, `custom_factor_backtest.py:232-249`).

### Acceptance A–D traceability vs evidence (all real numbers match)
- **A**: all 9 reported artifact hashes match files (`validation.json ad978b7a…`, values parquet `b5e09b20…`, spec `b8fe8fbb…`, reports `ab0df562…`/`a0745e0f…`/`176ac588…`, liq spec/report `4d1d1d8d…`/`b778873f…`); `metadata_hash f4892182…` recomputed; approval `apr_d6678c651e557020` review sha = sha256(`coordinator_review_A.txt`) = `fe10253e…`, aux hashes match; validation 17 PASS/2 WARN/0 FAIL (duplicate `amihud_20` exact rank 1.0, policy disclosed), 9 executions; h1/h2/h5/h10/h20 RankIC/t match md (`h5 +0.035168 t 4.7797`, `h20 +0.06468 t 5.083`); factor run `n=9,842,253`, coverage 0.99230; backtest baseline cum −38.50%, Sharpe −0.1335, MDD −63.38%, costs 217,295.87; 5 experiments + liq baseline (−98.56%, Sharpe −1.979) + 2 factor runs = 8 lab records (7 in A workspace + 1 in liq workspace); QG FAIL (survivorship critical, delisting non-critical, 10 WARN, formal/exploratory false); factor reproduce IDENTICAL (`9,842,253` vals, diff 0), cache IDENTICAL (18/0, 0.78 s), full NUMERICALLY_EQUIVALENT, external factor IDENTICAL (recomputed sha `b5e09b20…` = recorded), 31 nodes, 62.617 s, 12181.34 MB; 26 execution records (25 SUCCEEDED + 1 pre-fix FAILED, matching md wording).
- **B**: version history 1.0.0/1.1.0 (VALIDATED, never RESEARCHED), 1.0.1/1.1.1 (DRAFT, NOT_VALIDATED, never executed), final 1.0.2/1.1.2 (RESEARCHED, PASS); hashes/approvals match md; 1.0.0 test failure record `exec_20270102015702_a807ecdb` FAILED (6 failed/9 passed) as disclosed; validation counts 17/2/0 (1.0.2) and 18/1/0 (1.1.2), reference max diff 1.39e-17, dup WARN 0.9571; factor metrics match (`−0.062915 t −9.3037`, `−0.097317 t −8.9217`, `−0.054480 t −7.7041`, `−0.087363 t −7.5737`); backtests 60d +127.24% (Sharpe 0.509, costs 375,076) and 120d +162.86% (0.566, 297,517), 12 experiments matching md table; QG FAIL both; 4 factor reproduces IDENTICAL; cache IDENTICAL 19/0 both; 60d full NUMERICALLY_EQUIVALENT, external IDENTICAL, 32 computed, 58.444 s, 13453.75 MB, value sha `bc5e193f…` identical; bt120 full explicitly `NOT_RUN` in JSON; liq dry-run only (`ql_accept_842_b_liq` has no workspace/report, plan_hash disclosed); 51 execution records (50 SUCCEEDED + 1 FAILED), sum wall 360.2 s, peak 1164.9 MB. Only P2-8 sentence is wrong.
- **C**: 3 factors @1.0.0 hashes/approvals/aux hashes match; validations 18 PASS/1 WARN each, ref max diff 6.66e-16/8.88e-16, dup max corr 0.7167/0.8655/0.6174; factor metrics match md (`−0.004303 t −0.5416`, `−0.012706 t −1.2993`, `−0.010532 t −1.4558`); 18 backtest experiments + 3 factor runs = 21 lab records (all SUCCEEDED); baseline −72.90%/−60.07%/−43.85%, variants and QG FAIL all match; neutralized RankIC −0.01044/−0.01689/−0.01098; factor reproduce IDENTICAL ×3; cache IDENTICAL ×3 (19/0); primary full NUMERICALLY_EQUIVALENT, external IDENTICAL (recomputed sha `0f52e859…` = recorded), 32 computed, 57.144 s, 13123.45 MB; ordinary/upside full not run. Negative hypothesis retained, no direction flip.
- **D**: 1.0.0 → 1.0.1 test/version-label-only diff verified; all 21 `artifact_hashes` in D JSON match files; approvals (`apr_d1b5a66151da2d06`, `apr_5d86d7379d95742f`) and aux hashes match; factor metrics h1/h5/h10/h20, Q1/Q5 cum 42.803/1.698, mean weekly 0.5747%, turnover 73.54% match; backtests primary (7 experiments, baseline −27.65%, costs 687,112; no-op raw variation same hash `d6d1ddb467d8e71f` as baseline on e508243, disclosed; cost0 +79.67%, cost2 −74.69%, top20 −49.52%, top50 −10.24%, monthly −27.96%), liq (−26.18%), raw (−61.49%) match; failed immutable attempt retained as FAILED record with lineage; 10 lab records in `ql_accept_842_d` workspace (9 SUCCEEDED incl. 2 factor runs + 1 FAILED), 1 each in liq/raw; QG FAIL all; primary factor reproduce IDENTICAL, caches IDENTICAL (20/13/14 cached, 0 computed), primary full NUMERICALLY_EQUIVALENT (external IDENTICAL, recomputed sha `2159e192…` = recorded, 33 computed, 110.257 s, 9568.2 MB), liq full NUMERICALLY_EQUIVALENT (26 computed, 50.758 s, 12155.42 MB), raw full not run (cache only); interrupted exec `exec_20270102040144_5f6efaf1` exists SUCCEEDED; 40 execution records (38 SUCCEEDED + 2 FAILED).
- **Honesty checks:** no fabricated numbers found in A–D md/json vs evidence; all studies EXPLORATORY with quality gate FAIL (survivorship critical, delisting non-critical, reproducibility INCONCLUSIVE recorded before full repro); duplicate disclosures non-blocking with evidence; superseded versions and test-only fixes disclosed; skipped full reproductions/liquidity variant explicitly NOT_RUN; all factor runs and study specs are 2016-01-01..2025-12-31 (no 2026 tuning); directions frozen and negative results retained (A sign reversal after liquidity control; B h1/h2 sign contrary; C frozen hypothesis NOT SUPPORTED; D H4 tradability NOT SUPPORTED).

---

## Commands run (read-only against repo/evidence; synthetic temp only)

```bash
cd <worktree>/phase8-4-2-review-d
git log --oneline -8; git diff --stat 9b415916..a05d30b
# read docs/code/skills/tests (no writes)
.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py -q -k "rejected_immutable_spec or transformations_override"
.venv/bin/pytest tests/unit/test_phase8_4_2_custom_factors.py -q -k "version_lifecycle or cache_pollution or test_mode_stages"
.venv/bin/pytest tests/integration/test_phase8_4_2_cli.py -q -k "custom_factor_end_to_end or portfolio_backtest_report_reproduce"
.venv/bin/python /tmp/qr_842_d/review_d_checks.py     # synthetic env1-3: preflight immutability, transformations override, external tamper/missing/approval
.venv/bin/python /tmp/qr_842_d/review_d_checks2.py    # synthetic env4-5: version ordering/restore, idempotent rerun, dry-run
# inline python checks (read-only) over /tmp/ql_accept_842_{A,B,C2,D} and docs/research/phase8_4_2/*.{md,json}
#   artifact hash matches, version/approval/validation/experiment/reproduction cross-checks, factor metric extraction,
#   D diff, re-validation overwrite scenario (env3), custom-factor variation reproduction (env6), full-repro baseline hashes (env3)
git status --porcelain   # empty; HEAD a05d30bd00746efc6344f353bb225ca0c788d4b2
```

## Finding summary

| ID | Severity | Title |
|---|---|---|
| P1-1 | **P1** | Re-validation overwrites `validation.json` pinned by study specs → breaks cache/full reproduction (`E_EXTERNAL_FACTOR_PROVENANCE`) and loses validation history |
| P2-1 | P2 | Lexicographic version ordering mis-resolves “latest” (`1.9.0` > `1.10.0` > `1.2.0`) |
| P2-2 | P2 | `factor restore` does not restore snapshotted `tests/`/reference files |
| P2-3 | P2 | Missing external values/meta: uncaught `CompileError`; `MISSING_ARTIFACT` mapped to `NUMERICALLY_EQUIVALENT`; mixed classifications lose `FAILED` |
| P2-4 | P2 | `factor reproduce` ignores saved values-manifest hash → tampered meta `values_sha256` still `IDENTICAL`; prefix skipped via saved `window_start_row` |
| P2-5 | P2 | Identical study rerun returns `COMPLETED` but ingests 0 experiments with immutable-conflict warnings |
| P2-6 | P2 | Saved factor-run result artifact written before `experiment_id`/`run_id`/lifecycle/warnings linkage |
| P2-7 | P2 | Lifecycle event bugs (failed-validation branch unreachable, end-time `VALIDATING`) and `REJECTED`/`ARCHIVED` states have no CLI/API |
| P2-8 | P2 | `acceptance_B_residvol.md:224` false "matches recorded values sha256 `False`" (values sha are identical) |
| P2-9 | P2 | `acceptance_D_novel.md` counts (8 vs 9 SUCCEEDED; 39 vs 40 execution records) + RESULTS §8 `[code=…]` wording vs pre-fix retained record |
| P2-10 | P2 | Acceptance C discarded wrong-id attempt left stale `RUNNING` registry row/empty dir; not disclosed; no FAILED archive record |

**Verdict: FIX REQUIRED** — P1-1 must be fixed (and P2s addressed or explicitly waived) before merge.
