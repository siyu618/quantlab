# Backup & Recovery (7.1.7)

Module: `src/quantlab/operations/backup.py`. CLI:

```bash
uv run quantlab backup create [--label NAME] [--json]
uv run quantlab backup list [--json]
uv run quantlab backup verify [--backup-id ID | --path DIR] [--json]
uv run quantlab backup restore [--backup-id ID] --dry-run --json
uv run quantlab backup restore [--backup-id ID] --apply --to /isolated/target --json
uv run quantlab backup status [--json]
```

## Snapshots

`create_backup` writes a new directory `artifacts/backups/backup_<UTCstamp>[_label]/` (never
overwrites an existing backup) containing:

* consistent SQLite snapshots via the SQLite online backup API (`mode=ro` source) for
  `forward.sqlite`, `paper.sqlite`, and `predictions/publisher.sqlite` when present;
* referenced forward payload + publication confirmation files under `forward_payloads/`;
* `manifest.json` (`quantlab.backup_manifest.v1`) with `backup_id, label, created_at,
  data_version, code_version, files[{path,bytes,sha256,kind}], databases{per-table counts +
  canonical row hashes + integrity_check}, forward_payload_count, integrity_check,
  verification`.

`verify_backup` checks every file exists with matching size/SHA-256, opens each SQLite
snapshot read-only for `PRAGMA integrity_check`, verifies table counts match the manifest and
confirms recovery readiness. Corruption (byte changes, truncated DB, wrong manifest hash,
missing file/payload, missing manifest) is detected and restore refuses an unverified backup.

`list_backups` / `backup_status` report sizes, disk free, age, latest verification and a
retention report. Historical backups are never deleted automatically (`auto_delete_performed:
false`); `prune_candidates_report_only` is a report only.

## Restore drill

`restore_dry_run` verifies the backup and returns the restore plan without modifying anything
(`system_modified: false`). `restore_to_isolated(backup_dir, target_root,
production_artifacts_dir=...)` refuses the production artifacts directory and copies the
snapshots/payloads to an isolated tree, then runs `restore_drill` comparing:

* forward prediction count, observation hashes and evaluations;
* paper accounts (status, cash buckets, equity, NAV), positions (quantity/market value),
  orders, trades, ledger, NAV history, daily run statuses.

Tests: `tests/unit/test_phase7_1_backup.py` (5 tests) cover snapshot creation/manifest/hash
verification, list/status/retention, isolated restore drill comparisons, all corruption cases
including restore refusal, and CLI dry-run/apply.

## Production backup status (honest)

The existing production pre-Phase-7.1 backup
(`artifacts/backups/phase7_1_pre_20261229T232731Z/`) is a **legacy simplified manifest**
(`created_at` + `files` dict for forward.sqlite/paper.sqlite only; no publisher.sqlite,
no per-table hashes, no forward payload files). `verify_backup` now detects this format
and returns `ok=false`, `legacy_format=true`, `valid_phase7_1_backup=false`,
`recovery_ready=false` while still checking available file hashes and SQLite integrity
(never crashing). `list_backups`/`backup_status` report format and validity. It is **not**
a valid Phase 7.1 backup; the coordinator should run `quantlab backup create`, verify, and
an isolated restore drill on production. Historical backups are never deleted
automatically. The synthetic isolated drill passes (including payload hash verification and
restored payload_path rewriting); the legacy backup was not modified.

Round-2: backup source snapshot reads use shared immutable read-only URI when WAL is absent/empty; read-only open test verifies WAL/SHM sidecar mtimes untouched.
