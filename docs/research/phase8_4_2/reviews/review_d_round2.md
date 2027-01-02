# Phase 8.4.2 Independent Review D — Round 2

- **Reviewer:** independent reviewer D (same scope as round 1; no development context)
- **Worktree:** `<worktree>/phase8-4-2-review-d` @ `218428c7c01d802464785a6973b4c4637e3d3cb4` (round-1 base `a05d30b`; commits `f936a83` code/tests/frontend/Dockerfile + `218428c` docs/skills/corrections)
- **Date:** 2027-01-02
- **Scope:** verify each round-1 Reviewer-D finding (P1 and P2) is actually fixed in code/tests (not only docs); check for new P0/P1 regressions in the changed code.
- **Read-only:** repo, acceptance artifacts, production data/DBs untouched; all synthetic checks under `/tmp/qr_842_d` (`r2_checks.py`, targeted checks). Worktree clean at `218428c`.
- **Round-1 report:** `/tmp/phase8_4_2_review_d.md` (1 P1, 10 P2).

## VERDICT: **FIX REQUIRED** (1 new P1, 5 new/remaining P2; no P0)

All ten round-1 findings are addressed as claimed (D-P1-1 is genuinely fixed in code and tests; P2s fixed or explicitly disclosed/SDK-only). However, the round-2 metadata_hash algorithm change introduced a **new backward-compatibility regression** affecting every pre-upgrade registered version (including all acceptance A–D factor versions): unchanged workspace files no longer match their registered version snapshot (`working_matches_version` false), `factor test`/`factor run` fail with `E_FACTOR_VERSION_MISMATCH`, `factor restore` cannot repair it, and idempotent re-register fails with `E_FACTOR_VERSION_CONFLICT`.

---

## 1. Round-1 finding disposition table

| Round-1 finding | Status | Verification / evidence |
|---|---|---|
| **D-P1-1** (P1) re-validating immutable version overwrote `validation.json` pinned by study specs → broke cache/full reproduction | **FIXED** | Code: `custom_factor.py:888-934` `write_validation_record` appends content-addressed `validation_records/val_<stamp>_<sha12>.json` and writes `validation.json` only if absent (immutable once written); `custom_factor.py:937-1024` `latest_validation_record` / `update_validation_state` (metadata `latest_validation_record`, `validation_history`, `latest_validation_sha256`, `validation_period`); `custom_factor_backtest.py:81-107,308-309` pins the latest immutable record path+sha; `factor_validation.py:1546-1599` writes record + updates state + lifecycle. Independent synthetic check (`/tmp/qr_842_d/r2_checks.py` Part A): validation → record `val_20270101T224402674858Z_b6d41f43bb3e.json` + legacy `validation.json`; custom-factor backtest mode pins `validation_records/val_…json`; re-validation → `validation.json` bytes **unchanged**, new record `val_…fda0ad3c95a3.json`, metadata history len 2, latest pointer moved; study `cache_verification` **IDENTICAL** and `--mode full` **NUMERICALLY_EQUIVALENT** (`external_factor_reproduction` IDENTICAL, 0 diffs), baseline report bytes unchanged. Tests: `test_immutable_validation_evidence_and_blocked_preflight` (custom_factors.py:1210) and re-validate-after-study block in `test_builtin_duplicate_factor_is_nonblocking_and_recorded_in_backtest_lineage` (backtest_integration.py:589-606) — both pass. Blocked preflight (`APPROVAL_REQUIRED`/`UNAVAILABLE`) is ephemeral (`persisted: false`, no metadata/lifecycle/evidence change; verified in test). |
| **D-P2-1** (P2) lexicographic version ordering (`1.9.0` over `1.10.0`) | **FIXED (numeric); residual prerelease edge → new P2-2** | `custom_factor.py:519-553` `parse_version_key` + sorted `list_versions`/`resolve_version`. Independent check: versions `1.9.0,1.10.0,1.2.0` → order `['1.2.0','1.9.0','1.10.0']`, latest `1.10.0`. Test `test_semantic_version_ordering` (custom_factors.py:1115) passes. Prerelease ordering bug remains (see P2-2 below). |
| **D-P2-2** (P2) `factor restore` omitted snapshotted tests/reference | **FIXED** | `custom_factor.py:1068-1108` copies `versions/<ver>/tests/*` into workspace `tests/`, reports `restored_files` + `workspace_tests_restored`. Independent check: workspace tests `# test v2`/`# ref v2` → restore 1.0.0 → `# test v1`/`# ref v1`, `auxiliary_snapshot_mismatches == []`, `working_matches_version` true (for a new-code version). Docs updated. |
| **D-P2-3** (P2) `MISSING_ARTIFACT` mapped to `NUMERICALLY_EQUIVALENT`; mixed classifications lost `FAILED`; uncaught `CompileError` on missing external artifacts | **FIXED** (full mode); residual cache-mode error noted (P2-5) | `custom_factor_backtest.py:408-516` rank priority `FAILED/APPROVAL_REQUIRED(4) > MISSING_ARTIFACT(3) > DIFFERENT(2) > NUMERICALLY_EQUIVALENT(1) > IDENTICAL(0)`; `registry.py:748-781` returns structured `MISSING_ARTIFACT`/`DIFFERENT`/`FAILED` for any non-identical/non-numeric external result and wraps compile/execute errors. Independent check: missing values parquet → `factor reproduce MISSING_ARTIFACT`; `prepare_full_reproduction` overall `MISSING_ARTIFACT` (feature `MISSING_ARTIFACT`); study `--mode full` returned **structured** `classification=MISSING_ARTIFACT` with `external_factor_reproduction.classification=MISSING_ARTIFACT` and reason (no exception); missing meta same. Tests `test_factor_reproduce_manifest_tamper_and_missing_external_artifact` and `test_prepare_full_reproduction_classification_priority` pass (when run after full-flow test; see P2-3 standalone-test finding). |
| **D-P2-4** (P2) `factor reproduce` ignored saved values manifest (`values_sha256`, `window_start_row`) | **FIXED for valid parquet; corrupt/truncated parquet still raises before manifest check → new P2-1** | `custom_factor_tools.py:1392-1476`: checks saved parquet sha vs `meta.values_sha256`, saved `window_start_row` vs lineage-derived `expected_ws_row`, identity fields; mismatch → `classification=DIFFERENT` with `manifest_issues`. Independent check: tampered meta `values_sha256` → `DIFFERENT` (`saved_values_sha256_mismatch`); tampered `window_start_row` → `DIFFERENT` (`window_start_row_mismatch`); valid-parquet data tamper → `DIFFERENT` (`saved_values_sha256_mismatch`, `n_mismatch_exact=1`); clean manifest → `IDENTICAL`. Test passes. Corrupt parquet still crashes (see P2-1). |
| **D-P2-5** (P2) identical study rerun returned `ingested=0` with immutable-conflict warnings | **FIXED** | `workspace.py:240-248` `_record_fingerprint` now excludes volatile `execution_time_seconds`. Independent check: expression study ran twice → run1 `ingested=1` no warnings; run2 `COMPLETED`, `ingested=1`, no warnings, one immutable record retained (`rerun_expr__baseline`, `execution_time_seconds 0.545`); direct overwrite with different content still refused (`ValueError`). Same verified in test `test_builtin_duplicate…` (backtest_integration.py:576-587). |
| **D-P2-6** (P2) saved factor-run result artifact lacked run/experiment linkage | **FIXED** | `custom_factor_tools.py:1076-1199`: result JSON written only after experiment creation/lifecycle/next_actions; `--output` written after linkage. Independent check saved `metrics/*.json`: contains `experiment_id`, `run_id`, `lifecycle_updated_to_researched=true`, `artifacts`, `next_actions`, warnings. Test asserted in `test_cache_pollution_immutability_and_workspace_isolation` / C-P2-1 coverage. |
| **D-P2-7** (P2) lifecycle event bugs (unreachable failed branch, end-time VALIDATING) and `REJECTED`/`ARCHIVED` no CLI/API | **FIXED (lifecycle); WAIVED-with-reason (SDK-only states, documented)** | `custom_factor.py:606-630` `append_lifecycle(force=..., at=...)`; `factor_validation.py:1546-1599` records `VALIDATING` at `validation_started_at`, failure event with `validation FAILED (...)` reason (supersedes previous VALIDATED), `validation_history` status FAIL; independent check normal validation: `VALIDATING 22:43:58.352088Z < VALIDATED 22:44:02Z` (start time, not end). Test `test_validation_detects_lookahead_leak` asserts failure reason event/history; `test_immutable_validation_evidence_and_blocked_preflight` asserts event order — both pass. `REJECTED`/`ARCHIVED` now explicitly documented as SDK-only (`append_lifecycle`, no CLI) in `CUSTOM_FACTOR_SDK.md:228`, `DESIGN.md:179`, Skills (`sdk.md:95`, `SKILL.md:161`); policy disclosed per `CORRECTIONS.md:77` — waived with reason (no CLI command by explicit documented policy). |
| **D-P2-8** (P2) `acceptance_B_residvol.md:224` false “matches recorded values sha256 `False`” | **FIXED (report corrected)** | `acceptance_B_residvol.md:227` now states recomputed values sha256 `bc5e193f…` is **identical** to recorded; earlier phrasing identified as assembly typo; `CORRECTIONS.md` §2 explains (`identical=False` was overall study classification). Acceptance JSON unchanged. |
| **D-P2-9** (P2) `acceptance_D_novel.md` counts (8 vs 9 SUCCEEDED; 39 vs 40 execution records) + pre/post-fix `[code]` wording | **FIXED (report corrected)** | `acceptance_D_novel.md:234` now "**9 SUCCEEDED** (7 backtest + 2 factor runs) + 1 FAILED"; `:237` "**40** record.json files (38 SUCCEEDED + 2 FAILED)"; `:222` notes retained record lacks `[code=E_SPEC_IMMUTABLE]` added by `5e78ce3`; `RESULTS.md:469-476` wording clarified; `CORRECTIONS.md` §2. |
| **D-P2-10** (P2) acceptance C discarded wrong-id attempt left stale `RUNNING` registry row/empty dir undisclosed | **FIXED (disclosed); WAIVED-with-reason (no auto-repair)** | `acceptance_C_beta.md:354` now discloses stale `RUNNING` row for `ql_accept_842_c_down` (v1, no `runs` row), empty `research/phase4_1/ql_accept_842_c_down`, no FAILED lab record, excluded from counts, `research status` would report `RUNNING`; also in `CORRECTIONS.md` §2. Platform intentionally does not auto-repair old registry rows (disposition says disclosed) — waived with reason. |

---

## 2. Remaining / new findings

### P1-1 (NEW REGRESSION) — `metadata_hash` algorithm change breaks all pre-upgrade registered factor versions (`working_matches_version` false, `factor test`/`factor run` fail `E_FACTOR_VERSION_MISMATCH`, `restore` cannot repair, idempotent re-register conflicts)

- **Where:**
  - `src/quantlab/lab/custom_factor.py:363-397` (`metadata_hash` now includes `direction`, `source_type`, `source_reference`, `author_type`; previously excluded).
  - `src/quantlab/lab/custom_factor.py:577-598` (`working_matches_version` compares `metadata_hash(working_meta)` computed with the new algorithm against the stored `version_record["metadata_hash"]` computed by the old algorithm).
  - `src/quantlab/lab/custom_factor.py:672-698` / `register_factor`: recomputed `content_hash` differs from the stored old content hash → `E_FACTOR_VERSION_CONFLICT` when re-registering the same unchanged version.
  - `src/quantlab/lab/custom_factor_tools.py:573-579` (`run_factor_test`) and `:939-945` (`run_custom_factor`) raise `E_FACTOR_VERSION_MISMATCH` before any execution when `working_matches_version` is false.
  - No legacy-hash fallback/migration exists (`grep` over `src/quantlab/lab` finds none; `CORRECTIONS.md`/`CUSTOM_FACTOR_SDK.md` do not mention a migration).
- **Concrete failure scenario (reproduced on copied acceptance workspaces):** the round-2 change was made to satisfy A-P2-7/C-P2-5, but every version registered before `f936a83` stored `metadata_hash`/`content_hash` computed with the old field set. Copying acceptance A `amihud_illiq_20@1.0.0` and D `signed_amount_imbalance_20@1.0.1` workspaces (files unchanged; `factor.py` sha == snapshot `code_hash`; stored `metadata_hash` == old-algorithm hash, != new-algorithm hash) into `/tmp/qr_842_d/compat2`:
  - `working_matches_version(...)` → `(False, 'working metadata.yaml differs from registered version (register a new version)')` for both (even though `metadata.yaml` is byte-identical to the snapshot).
  - `run_factor_test(..., version=aver)` → raises `FactorAssetError E_FACTOR_VERSION_MISMATCH: working files do not match registered version 1.0.0: working metadata.yaml differs…`.
  - `register_factor(..., version=aver)` → raises `E_FACTOR_VERSION_CONFLICT: version already exists with different content`.
  - `restore_version(..., aver)` completes, but `working_matches_version` **still returns False** afterwards.
  - Direct Python check across acceptance A/B/C/D versions: `metadata_hash` stored values (`f4892182…`, `7156aa56…`, `2293bfe2…`, `4b2caa95…`) match the old algorithm and differ from the new algorithm for all four.
- **Impact:** previously registered immutable versions (including all acceptance A–D factor versions kept as evidence, and any workspace created on earlier branch commits) are self-inconsistent after upgrade: `factor inspect` reports `working_files_match_registered_version=false`; `factor versions` reports `working_matches_latest=false`; `factor test`/`factor run` are blocked; `factor restore` cannot restore a matching state; re-registering the unchanged version conflicts. Fresh workspaces created after `f936a83` are unaffected (synthetic env r2 cleanly registers/validates/runs).
- **Suggested fix:** keep backward compatibility in read paths, e.g.:
  - compare working metadata against the registered record fields with a helper that accepts either the current `metadata_hash` **or** the legacy hash computed from the same record fields (or store an `metadata_hash_version`/`hash_algorithm` marker in version metadata and compare using the matching algorithm); and
  - in `register_factor`, treat an existing version whose legacy `content_hash` matches a legacy recomputation as `created=False` instead of `E_FACTOR_VERSION_CONFLICT`;
  - alternatively freeze old algorithm detection via stored record field list, and document any intentional incompatibility/migration if pre-upgrade workspaces are declared unsupported (currently docs claim snapshots are immutable and `restore` returns working files to a matching state).
  - Add a compatibility regression test using a stored old-algorithm version record (metadata_hash computed without direction/source/author).

### P2-1 (RESIDUAL of D-P2-4) — Corrupt/truncated saved values parquet makes `factor reproduce` raise uncaught `polars ComputeError`; manifest sha is verified only *after* parsing the parquet

- **Where:** `src/quantlab/lab/custom_factor_tools.py:1392` calls `_load_values_dense(...)` (`pl.read_parquet`) before the manifest verification at `:1397-1424`.
- **Concrete scenario (reproduced):** append bytes (or truncate/corrupt) to `versions/<ver>/values/<run>.parquet` (keeping meta unchanged — corruption/tamper scenario) and run `factor reproduce` → raises `polars.exceptions.ComputeError: parquet: File out of specification: The file must end with PAR1 or PARE` instead of a `DIFFERENT`/`MISSING_ARTIFACT` classification with `manifest_issues`. Study-level behavior is safe/honest: `research reproduce --mode full` returns structured `FAILED` (`external_factor_reproduction.classification=FAILED`), `--mode cache_verification` raises `CompileError E_EXTERNAL_FACTOR_PROVENANCE: values sha256 mismatch`.
- **Suggested fix:** compute `sha256(values_path)` and compare against `meta.values_sha256` **before** reading the parquet; verify `window_start_row`/identity from meta JSON first; wrap `_load_values_dense` parse errors as manifest issue → `DIFFERENT` (or MISSING/INVALID) classification. Add a regression test with truncated/garbage parquet bytes.

### P2-2 (RESIDUAL of D-P2-1) — Semantic version ordering treats prerelease as *newer* than its release (`2.0.0-rc1` resolves as latest over `2.0.0`)

- **Where:** `src/quantlab/lab/custom_factor.py:519-531` `parse_version_key`: `re.findall(r"\d+|[A-Za-z]+", version)` builds tokens where text sorts `(0,0,text)` before numeric `(1,n,"")`; comparing tuples `(2,0,0)` vs `(2,0,0,text)` makes the shorter release tuple sort first, so `2.0.0-rc1` sorts **after** `2.0.0` and `resolve_version` returns `2.0.0-rc1` as "latest".
- **Concrete scenario (reproduced in r2_env4):** register `2.0.0` then `2.0.0-rc1` (both allowed by the version regex) → `list_versions` order `[..., '2.0.0', '2.0.0-rc1']`, `resolve_version` default = **`2.0.0-rc1`**. Commands without `--version` act on the prerelease instead of the final release.
- **Suggested fix:** implement standard ordering: numeric release components, then prerelease absent > prerelease present (e.g., key component tuple where release `(1, ())` sorts after prerelease `(0, tokens)`), or state/validate supported version format (e.g., only numeric dotted versions) and reject prerelease labels.

### P2-3 (NEW test defect) — New test `test_factor_reproduce_manifest_tamper_and_missing_external_artifact` fails standalone (depends on earlier test in module creating study `unit_custom_bt`)

- **Where:** `tests/unit/test_phase8_4_2_backtest_integration.py:785-828`; line 818 `rec = ereg.get_spec_record(store, rid)` assumes the registered study `rid="unit_custom_bt"` exists, but the module-scoped `bt_env` fixture (`:187-230`) only creates the factor workspace/run; the backtest study is created by the earlier test `test_backtest_full_flow_report_experiments_and_full_reproduce` (`:235`).
- **Concrete scenario (reproduced):**
  - `.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py -q -k "manifest_tamper or classification_priority or rejected_immutable_spec or transformations_override"` → `..F.` — **FAILED** `test_factor_reproduce_manifest_tamper_and_missing_external_artifact` with `TypeError: 'NoneType' object is not subscriptable` at line 819.
  - `.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py -q -k "backtest_full_flow or manifest_tamper"` → **2 passed** (passes only when the earlier test ran first).
- **Suggested fix:** have the test create/ensure its own study (e.g., call `run_backtest` on a fresh `research_id` inside the test or a fixture), rather than relying on another test's side effects; full-suite ordering hides the dependency.

### P2-4 (NEW minor interaction) — Re-validating a version changes the latest immutable validation record, so re-running the identical backtest command on an existing study now fails `E_SPEC_IMMUTABLE`

- **Where:** `src/quantlab/lab/custom_factor_backtest.py:81-107,308-309` embeds the latest validation record's path+sha in the external factor spec; `src/quantlab/lab/custom_factor.py:888-934` writes a new `validation_records/val_<stamp>_…json` on every validation; `engine/registry.py:161-165` rejects a changed spec hash for an existing study.
- **Concrete scenario (reproduced in r2_env):** validate → build backtest `r2_custom` → re-validate same version (PASS; old study still reproduces IDENTICAL/NUMERICALLY_EQUIVALENT) → re-run the identical `run_backtest` command with same `research_id` → raises `RegistryError E_SPEC_IMMUTABLE` (new FAILED experiment record `r2_custom_16c3adea8f`, prior study intact). Before the fix this also failed (because validation.json bytes changed), so it is not a new regression from round 2, but the new append-only record design preserves old studies while making repeated identical backtest commands non-idempotent after re-validation.
- **Suggested fix (optional):** reuse a prior validation record when an identical validation (same version/range/checks content) is re-executed, or document that re-validation after study creation requires a new study ID.

### P2-5 (RESIDUAL of D-P2-3, low) — `research reproduce --mode cache_verification` with missing/corrupt external values still raises `CompileError E_EXTERNAL_FACTOR_PROVENANCE` rather than returning a structured `MISSING_ARTIFACT`/`FAILED` classification

- **Where:** `src/quantlab/engine/registry.py` cache branch (`_reproduce_research_impl(mode="cache_verification")`) calls `compile_spec_v2(rec["spec"], store=store, …)` without wrapping; missing/corrupt values file → `CompileError E_EXTERNAL_FACTOR_PROVENANCE`. Verified: delete values parquet / corrupt it → `cache_verification` raises `CompileError E_EXTERNAL_FACTOR_PROVENANCE` (full mode now returns structured `MISSING_ARTIFACT`/`FAILED`). This is an honest explicit error (not false IDENTICAL/false classification), so it is low severity; the disposition "registry returns structured MISSING_ARTIFACT/FAILED and wraps compile/execute errors" holds for `full`, not cache. No action strictly required if error behavior for cache provenance failures is accepted; document or wrap if uniformity desired.

---

## 3. Verified unaffected / positive checks

- **P1b fixes still pass** on `218428c`: `test_rejected_immutable_spec_does_not_mutate_working_config_or_artifacts`, `test_transformations_override_variation_removes_neutralization_generically` (both passed in targeted run). Round-1 deep checks (config bytes/inode/mtime, registry rows/sha, report/experiments unchanged; raw override equals genuine raw study) were not regressed by inspected changes (`engine/expander.py`/`compiler.py` unchanged in this diff).
- **Aux-snapshot binding** (`custom_factor.py:817-877`, `research_execution.py:240-252,987-999`, `custom_factor_tools.py:654-713`): workspace tests/reference must equal version snapshot; mismatch returns `APPROVAL_REQUIRED`/`E_FACTOR_CONTENT_MISMATCH` with restore action; acceptance current versions' workspace tests match snapshots (A 1.0.0, B 1.0.2/1.1.2, C all three, D 1.0.1 verified by hashes); superseded versions' snapshots preserved and restorable.
- **New validation wiring**: new record payload has start/end (`2023-10-09..2024-05-17` synthetic), identity fields (`factor_id/factor_version/code_hash/content_hash`) used by `verify_validation_evidence`; `metadata.latest_validation_record` under `validation_records/`; `validation.json` legacy copy written once (`legacy_validation_json_written=True` first time, `False` on re-validation); blocked preflight persists nothing.
- **Targeted tests run (all pass unless noted):**
  - `.venv/bin/pytest tests/unit/test_phase8_4_2_custom_factors.py -q -k "semantic_version_ordering or immutable_validation_evidence or blocked_execution_and_aux_snapshot_mismatch or validation_detects_lookahead_leak or test_mode_stages"` → **5 passed** (18.5 s)
  - `.venv/bin/pytest tests/integration/test_phase8_4_2_cli.py -q -k "custom_factor_end_to_end or portfolio_backtest_report_reproduce or expression_validation_legacy"` → **3 passed** (23.3 s)
  - `.venv/bin/pytest tests/unit/test_phase8_4_2_web.py -q` → **2 passed** (1.1 s)
  - `.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py -q -k "backtest_full_flow or manifest_tamper"` → **2 passed** (16.7 s)
  - `.venv/bin/pytest tests/unit/test_phase8_4_2_backtest_integration.py -q -k "manifest_tamper or classification_priority or rejected_immutable_spec or transformations_override"` → **1 failed** (`test_factor_reproduce_manifest_tamper_and_missing_external_artifact`, standalone ordering; see P2-3)
- **Independent scripts:** `/tmp/qr_842_d/r2_checks.py` (validation immutability + post-revalidation cache/full reproduction + manifest tamper/missing + version ordering/restore + legacy compatibility) and inline checks (corrupt parquet, valid-parquet tamper, expression rerun, legacy compat copies).
- **Docs/Skills/corrections**: round-1 doc P2-8/9/10 corrections verified in `acceptance_B_residvol.md:227`, `acceptance_D_novel.md:222,234,237`, `acceptance_C_beta.md:354`, `RESULTS.md:469-476`, `PHASE8_4_2_REVIEW.md` D table, `PHASE8_4_2_CORRECTIONS.md`; `REJECTED/ARCHIVED` documented SDK-only; validation counts 18 expression / 19 Python consistent with code (`factor_validation.py` checks list); metadata_hash new field list documented (`CUSTOM_FACTOR_SDK.md:76`).

---

## 4. Commands run

```bash
cd <worktree>/phase8-4-2-review-d
git log --oneline -8; git diff --stat a05d30b..218428c
git diff a05d30b..218428c -- src/quantlab/lab/{custom_factor,custom_factor_backtest,custom_factor_tools,factor_validation,research_execution,workspace}.py src/quantlab/engine/registry.py
# targeted pytest selections listed in §3
.venv/bin/python /tmp/qr_842_d/r2_checks.py
# inline read-only checks: metadata_hash old/new on acceptance A/B/C/D records; legacy compat copies under /tmp/qr_842_d/compat2;
# corrupt/valid parquet tamper; expression rerun; acceptance validation start/end; acceptance workspace-test vs snapshot hashes
git status --porcelain   # empty; HEAD 218428c7c01d802464785a6973b4c4637e3d3cb4
```

## 5. Finding summary (round 2)

| ID | Severity | Title | Status |
|---|---|---|---|
| P1-1 | **P1 (new regression)** | `metadata_hash` algorithm change breaks pre-upgrade registered versions (`working_matches_version` false, `factor test`/`run` `E_FACTOR_VERSION_MISMATCH`, `restore` cannot fix, re-register conflicts) | Open |
| P2-1 | P2 (residual D-P2-4) | Corrupt/truncated values parquet → uncaught `polars ComputeError` in `factor reproduce` (manifest sha checked after parsing) | Open |
| P2-2 | P2 (residual D-P2-1) | Prerelease version ordering: `2.0.0-rc1` resolves as latest over `2.0.0` | Open |
| P2-3 | P2 (new test defect) | New manifest-tamper/missing-artifact test fails standalone due to module-fixture ordering dependence | Open |
| P2-4 | P2 (minor interaction) | Re-validation changes latest validation record → identical backtest rerun on existing study `E_SPEC_IMMUTABLE` | Open (optional) |
| P2-5 | P2 (low residual D-P2-3) | Cache `research reproduce --mode cache_verification` missing/corrupt external still raises `CompileError` instead of structured classification | Open (optional) |

**Verdict: FIX REQUIRED** — round-1 findings are fixed, but new P1-1 (legacy metadata_hash compatibility) must be fixed (or explicitly declared unsupported with migration docs) before PASS; P2-1/P2-2/P2-3 are evidence-backed remaining defects worth fixing; P2-4/P2-5 may be waived with explicit reason.
