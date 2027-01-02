# Phase 8.4.2 Independent Review Round 3 — Reviewer C (Agent UX, Skills, CLI, Tool Catalog, Minimal Read-Only Web)

- Reviewer: independent reviewer C (round 3, read-only; no development context)
- Worktree: `<worktree>/phase8-4-2-review-c` @ `402c07adc5f8f757fe0ee2991714a02a2e3cf17c` (round-2 base `218428c`; commits `7f03246` code/tests, `402c07a` docs/skills/corrections/review record)
- Round-2 report: `/tmp/phase8_4_2_review_c_r2.md` (P0 0, P1 1, P2 2)
- Read-only: repository/acceptance/production files untouched (`git status` clean); all CLI probes used fresh synthetic TEST DATA under `/tmp/qr_842_c/r3/`; only read-only probes against acceptance `/tmp/ql_accept_842_*` (no writes).

## Verdict

**PASS** — **P0: 0, P1: 0, P2: 0 blocking (one minor non-blocking P2 note)**. My round-2 P1 (`versions/<ver>/validation.json` null placeholder for new Python factors) and both round-2 P2s (Dockerfile/`.dockerignore`/runner import path; aux snapshot mismatch error-code and inspect consistency) are genuinely fixed in code and verified by targeted tests and CLI probes. No new P0/P1 regression found in the touched code within my scope.

---

## 1. Round-2 findings → verification / disposition

| Round-2 finding | Verification (code + tests + CLI probes) | Disposition |
|---|---|---|
| **C-R2-P1** newly registered Python factors' `versions/<ver>/validation.json` remained the registration `null` placeholder forever | `custom_factor.py:842-844`: `register_factor` no longer writes a placeholder. `custom_factor.py:1000-1065`: `write_validation_record` writes `validation.json` when absent, replaces a legacy `null` placeholder exactly once (`legacy_replaceable = existing_legacy is None`), and never overwrites an existing non-null record; persisted payload has `persisted: true` (`factor_validation.py:1598-1599`). CLI probe `/tmp/qr_842_c/r3` fresh Python factor `py_r3@1.0.0`: after register `validation.json` absent; first `factor validate` → `PASS`, `persisted=True`, `legacy_validation_json_written=True`, `validation.json` = full PASS payload (`status=PASS`, `persisted=True`), 1 record; second validate → `validation.json` SHA unchanged, `legacy_written=False`, 2 records, metadata latest pointer/history updated. Legacy-null simulation (`leg_r3`: wrote `null\n` before validate) → first validate upgraded `validation.json` to PASS (`legacy_written=True`), second validate kept bytes identical (`same=yes`). Mismatch-blocked validate left `validation.json` unchanged (`legacy_validation_sha256` in metadata equals current `validation.json` sha). Tests `test_immutable_validation_evidence_and_blocked_preflight` and `test_legacy_metadata_hash_scheme_compatibility` (29 unit tests pass). Docs updated consistently (`CUSTOM_FACTOR_SDK.md:29,258-261`, `SKILL.md:46`, `CORRECTIONS.md:133-136`). | **FIXED** |
| **C-P2-1** `docker/Dockerfile.research` incomplete (missing runner deps) and no `.dockerignore` | `docker/Dockerfile.research:17,25-26`: installs `numpy polars pyyaml pytest`, copies only `pyproject.toml` + `src/quantlab`; `.dockerignore` added (excludes `.venv`, `data`, `artifacts`, `.git`, `web/node_modules`, `docs`, `tests`, configs, DB/parquet/secrets). `src/quantlab/lab/__init__.py` rewritten to PEP 562 lazy exports. Subprocess probe with `duckdb/pyarrow/fastapi/typer/plotly/akshare/scipy/sklearn/pandas/baostock/pdfplumber/pypdfium2` import-blocked: `import quantlab.lab.custom_factor` and `import quantlab.lab.custom_factor_runner` both succeed (rc 0), so the runner path only needs the installed deps. Container backend remains honestly UNAVAILABLE/unverified live (disclosed; no Docker run claimed). | **FIXED** (structurally; live container run still unverified/disclosed) |
| **C-P2-2** aux snapshot mismatch error-code inconsistency (`factor test`→`E_APPROVAL_REQUIRED`, `factor validate`→`E_FACTOR_VALIDATION_FAILED`, persisted FAIL/superseded lifecycle; `factor inspect` ignored aux drift) | `custom_factor_tools.py:642-666, 750-795` (`factor test` status `CONTENT_MISMATCH`; `cli_custom.py:241-246` → `E_FACTOR_CONTENT_MISMATCH`), `factor_validation.py:807-846` (ephemeral `status=CONTENT_MISMATCH`, `save=False`, no evidence/metadata/lifecycle change; `next_actions` restore/register), `custom_factor_tools.py:966-976` (`factor run` → `E_FACTOR_CONTENT_MISMATCH`), `custom_factor.py:1349-1416` (`inspect` effective working match false + `auxiliary_snapshot_mismatches`), `custom_factor_tools.py:510-546` (`factor versions` exposes aux mismatch), `cli_custom.py:834-853` (validate CLI code/message/actions). CLI probe after editing `tests/test_factor.py` on approved `py_r3`: `factor test` → `E_FACTOR_CONTENT_MISMATCH` (restore/register next_actions); `factor validate` → `E_FACTOR_CONTENT_MISMATCH`, `factor_validation.status=CONTENT_MISMATCH`, `persisted=False`, `failed_checks=['auxiliary_snapshot_binding']`; `factor run` → `E_FACTOR_CONTENT_MISMATCH`; `approve` → `E_FACTOR_CONTENT_MISMATCH`; `factor inspect` → `working_files_match_registered_version=False` (`working_code_metadata_match=True`, `auxiliary_snapshot_matches=False`, mismatch lists `tests/test_factor.py`). After `factor restore --version 1.0.0` → `factor test` PASS. Optional-file behavior (B-N-P1-1): deleting workspace `tests/reference.py` → inspect `auxiliary_snapshot_missing_optional_files=['tests/reference.py']`, `working_files_match=True`, aux match True; `factor test`/`factor validate` PASS (reference WARN "no independent reference implementation found"). Tests `test_blocked_execution_and_aux_snapshot_mismatch` + new CLI integration test pass. | **FIXED** |

---

## 2. Remaining / new findings

### P0 — none
### P1 — none
### P2 (non-blocking)

- **P2-note**: `factor run` failure for aux snapshot mismatch returns `E_FACTOR_CONTENT_MISMATCH` with generic placeholder `next_actions` (`--research-id <rid> --factor-id <fid> --version <ver>`) from `_EXTRA_NEXT_ACTIONS` (`cli_custom.py:68-71`), whereas `factor test` / `factor validate` fill the actual ids. Error code/message/restore guidance are correct and the CLI tests pass; cosmetic consistency only, not blocking.

## 3. Regression / integrity checks performed

- Targeted tests: `pytest -q tests/unit/test_phase8_4_2_custom_factors.py tests/unit/test_phase8_4_2_backtest_integration.py tests/integration/test_phase8_4_2_cli.py tests/unit/test_phase8_4_2_web.py` → **44 passed** (29 + 8 + 5 + 2; matches `RESULTS.md:118` new-test breakdown and full-suite claim 741 = 697 + 44). Web/frontend not otherwise changed in this round; frontend not re-run (no `node_modules`); full backend suite/ruff not re-run per instructions.
- Fresh CLI probe on `r3py@1.0.0` (Python): init/register/approve/validate ×2/test/run/reproduce/versions/restore/inspect/mismatch paths all behave as documented; persisted `factor run` result JSON still carries `run_id`/`experiment_id`/`artifacts`/`next_actions`/`lifecycle_updated_to_researched` and matches envelope `run_id`; `factor reproduce` → `IDENTICAL` (values/metrics diff 0.0); metadata `metadata_hash_version=2`, `content_hash_version=2`.
- Legacy compatibility (D-R2-P1, read-only): `working_matches_version` on existing acceptance snapshots `/tmp/ql_accept_842_A` (`amihud_illiq_20@1.0.0`), `_B` (`mm_resid_vol` latest `1.1.2`), `_C2` (`beta_downside@1.0.0`), `_D` (`signed_amount_imbalance_20` latest `1.0.1`) → all `True` with no writes; semantic version ordering retains latest versions correctly.
- Docs/Skills/acceptance corrections inspected: `REVIEW.md` round-2 disposition table, `CORRECTIONS.md` §1a, `CUSTOM_FACTOR_SDK.md`/Skills validation-evidence + aux-binding wording, acceptance D §6.3/§6.5 quantile-overlap caveat marks (explanatory only, artifacts unchanged, no results altered); no new fabricated claims or stale contradictions found in my scope.
- No production/acceptance/repo files modified (`git status` clean).

## 4. Final verdict

**PASS** — 0 P0, 0 P1, 0 blocking P2. Round-2 P1 (`validation.json` first-record/immutability) and P2s (Dockerfile/lazy import; aux mismatch error consistency + inspect) are fixed and verified with code, tests, and live CLI probes; the sole remaining P2 is a cosmetic placeholder in `factor run` error `next_actions`.
