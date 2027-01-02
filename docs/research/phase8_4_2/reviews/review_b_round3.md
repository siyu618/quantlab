# Phase 8.4.2 — Independent Review B, Round 3
## Execution security, isolation, resource limits and data protection

- **Reviewer B**, read-only; **commit** `402c07adc5f8f757fe0ee2991714a02a2e3cf17c`
  (round-2 base `218428c`; new commits `7f03246` code/tests, `402c07a` docs/skills/corrections/review record).
- Worktree `<worktree>/phase8-4-2-review-b`; probes only in `/tmp/qr_842_b/`.
- References: `/tmp/phase8_4_2_review_b_r2.md`, `docs/PHASE8_4_2_REVIEW.md` round-2 section,
  `docs/PHASE8_4_2_CORRECTIONS.md`, `git diff 218428c..402c07a`.

## Verdict

**PASS** — 0 × P0, 0 × P1, 1 × residual P2 (documented/non-blocking) + 3 minor notes.
All round-2 findings are genuinely fixed in code and tests, including **N-P1-1** (optional
reference/test deletion no longer blocks execution/validation). No new P0/P1 regression found
in the touched code. Repository clean; acceptance/production untouched.

## Round-2 finding disposition

| Round-2 finding | Verification / evidence (round 3) | Status |
|---|---|---|
| **N-P1-1 (P1)** deleting optional `tests/reference.py` / `tests/test_factor.py` blocked test/run/validate with `E_FACTOR_CONTENT_MISMATCH` and persisted validation FAIL | `custom_factor.py:926-958`: `auxiliary_snapshot_mismatches` now checks only `set(ws) & set(snap)` content equality + `set(ws) - set(snap)` extra files; snapshot-only files go to `auxiliary_snapshot_missing_optional` (`:961-974`). `research_execution.py:988-1000` and `record_approval` (`:240-252`) use the blocking set only. `custom_factor_tools.py:645-666` (`factor test`), `:966-974` (`factor run`), `factor_validation.py:809-847` (early ephemeral `CONTENT_MISMATCH` preflight, `save=False`). **Independent probe** `/tmp/qr_842_b/probe_r3.py`: after deleting `reference.py` post-approval → `factor test PASS`, `factor run OK`, `factor reproduce IDENTICAL`, `validate PASS persisted=True` (ref WARN), `inspect working_match=True` with `missing_optional=['tests/reference.py']`; after deleting both test+reference → `factor test PASS` (`test_execution=None`, smoke SUCCEEDED), `validate PASS`, `run OK`. Tests: `test_optional_reference_and_test_deletion_and_present_change_mismatch` (`custom_factors.py:1432-1511`), `test_cli_optional_aux_deletion_and_content_mismatch_consistency` (`cli.py:594`), both passed. | **FIXED** |
| **N-P2-1** `factor test` mismatch returned `APPROVAL_REQUIRED`/`E_APPROVAL_REQUIRED` with approve action | `custom_factor_tools.py:645-663,750-790` returns status `CONTENT_MISMATCH` with restore/new-version actions only; `cli_custom.py:241-245,835-839` maps to `E_FACTOR_CONTENT_MISMATCH` and `factor validate` returns ephemeral `CONTENT_MISMATCH` (`persisted=false`). Probe: test `CONTENT_MISMATCH`, validate `CONTENT_MISMATCH persisted False failed=['auxiliary_snapshot_binding']`, run `E_FACTOR_CONTENT_MISMATCH`, approve `E_FACTOR_CONTENT_MISMATCH`, inspect `working_files_match=False`; CLI test passed (asserts codes/actions/no persisted FAIL + restore→PASS). | **FIXED** |
| **N-P2-2** `metadata_hash` scheme change broke pre-fix version records | `custom_factor.py:380-466,569-620,764-782`: scheme-2 hash + `metadata_hash_version`/`content_hash_version` markers; `metadata_hash_matches` accepts legacy scheme-1 hash for unmarked records; `register_factor` accepts legacy content hash idempotently; `working_matches_version` uses `metadata_hash_matches`. Probe `/tmp/qr_842_b/probe_r3b.py` simulating a legacy record (+legacy approval hashes): `working_matches=True`, `factor test PASS`, `factor run OK`, `validate PASS`, re-register `created=False`, approval lookup OK. Test `test_legacy_metadata_hash_scheme_compatibility` (`custom_factors.py:1512-1580`) passed; docs `CUSTOM_FACTOR_SDK.md:83-90`. | **FIXED** |
| **N-P2-3** `Dockerfile.research` `COPY .` with no `.dockerignore` | `.dockerignore` added (excludes `.git/.venv/data/artifacts/web/node_modules/docs/tests/configs/scripts/*.sqlite/*.parquet/*.duckdb/*.pem/*.key/.env`); `docker/Dockerfile.research` now copies only `pyproject.toml` + `src/quantlab` and installs `numpy polars pyyaml pytest`; `lab/__init__.py` lazy PEP 562 exports. Test `test_lab_lazy_exports_dockerfile_dependencies_and_dockerignore` (`custom_factors.py:1731`) passed (import graph + Dockerfile/.dockerignore assertions). | **FIXED (structurally; image still unbuilt/unverified — disclosed)** |
| **N-P2-4** container cancel hardcoded `docker`; no RUNNING/cancel test | `research_execution.py:1130-1190` records `container_runtime`/`runtime`/`container_name`; `cancel_execution` (`:1432-1447`) uses stored runtime → env → live probe, never hardcoded docker; test-mode `PYTHONPATH=/work:/opt/quantlab/src` (`:872`). Test `test_container_running_record_runtime_and_cancel` (`custom_factors.py:1638-1729`, fake podman) passed: RUNNING record has runtime/name, cancel calls `podman kill <name>`. | **FIXED** |
| **N-P2-5** non-empty WAL without `-shm` caused sidecar creation/error | `storage/metadata.py:191-266`: clean WAL → `mode=ro&immutable=1`; non-empty WAL + `-shm` → `mode=ro`; non-empty WAL without `-shm` → copy DB+WAL to private temp dir, read `mode=ro`+`query_only=ON`, remove temp dir; missing DB → `None`. Test `test_warehouse_metadata_readonly_nonempty_wal_no_sidecars` (`custom_factors.py:1762`, read-only target dir 0555) passed: WAL row visible, no sidecars, mtime unchanged. | **FIXED** |
| **N-P2-6** tautological assertion / order-dependent tests / CLI restore coverage | `smoke_limits` tautology removed (grep none); `_ensure_base_study` added (`backtest_integration.py:236,393,811`) — `test_backtest_preflight...` and `test_factor_reproduce_manifest...` now pass standalone (`..`); CLI aux test asserts `restore` → `tests/reference.py` restored → `factor test PASS`. | **FIXED** |

## Remaining / new findings

- **P2 (residual, documented):** legacy (pre-`f936a83`) version records are accepted under
  scheme-1 hash, so edits to the four fields scheme 1 did not hash (`direction`,
  `source_type`, `source_reference`, `author_type`) are not detected until a new version
  is registered (`docs/PHASE8_4_2_REVIEW.md` honest limits; SDK migration note). Non-blocking
  and unavoidable without rewriting immutable records.
- **Minor notes (non-blocking):**
  1. `storage/metadata.py:191-266` temp-snapshot copy in the non-empty-WAL-without-shm edge
     copies the full `meta.sqlite` (~239 MB in production) to `/tmp` per read; if temp copy
     fails (disk full) fallback is direct `mode=ro` on the original (could create `-shm` in a
     writable data dir / fail on read-only dir). Edge only (crash residual), tests pass.
  2. Present-but-changed/extra workspace tests/reference blocks `factor run` for all modes
     (including `mode="factor"` that does not stage them) — deliberate strict snapshot-binding
     policy, documented and consistently reported with restore/new-version actions. Not a
     regression from round-3; acceptable.
  3. `engine/registry.py:668-710` cache-verification exception classification is
     message-substring heuristic (`"missing"`, `"mismatch"`, ...) for non-external failures;
     structured codes preferred where available (Reviewer D/A area, non-blocking).

## Verification notes

- **Tests run (targeted, all passed):** full `tests/unit/test_phase8_4_2_custom_factors.py`
  (29 passed), new round-3 unit subset (7 passed), `test_warehouse_metadata_readonly_nonempty_wal_no_sidecars`
  + `test_lab_lazy_exports_dockerfile_dependencies_and_dockerignore` (2 passed),
  `tests/unit/test_phase8_4_2_web.py` (2 passed), CLI
  `test_cli_optional_aux_deletion_and_content_mismatch_consistency` (1 passed), standalone
  `test_backtest_preflight...` + `test_factor_reproduce_manifest...` (2 passed);
  `ruff check` on changed files: all checks passed.
- **No new P0/P1 regression in touched code:** approval gating/aux hash binding, lock-before-slice
  cleanup, `tmp_quota_not_enforced`, container UNAVAILABLE honesty + approval-before-backend,
  read-only metadata, no-label data boundary, workspace path guards, immutable validation
  records (`write_validation_record` null-placeholder upgrade once, non-null never overwritten),
  and preflight immutability all remain intact; diff grep shows no new writes outside
  workspace/artifact paths and no execution/eval paths.
- **Read-only constraints:** repository `git status` clean; acceptance `/tmp/ql_accept_842_*`
  unchanged since round 2 (0 files modified after 2027-01-02 06:30; only explanatory Markdown
  caveats added to `acceptance_D_novel.md`, JSONs unchanged); production `data/` dir mtime
  unchanged (Jan 2 05:26:19), `meta.sqlite` Jan 1 22:10, `paper.sqlite`/`forward.sqlite` Dec 31;
  no private paths/secrets in new docs/skills; RESULTS reports 741 passed / 2 skipped
  (697 baseline + 44 Phase 8.4.2 tests) consistent with test counts (29+8+5+2).
