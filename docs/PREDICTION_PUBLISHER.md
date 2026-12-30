# Unified Prediction Publisher (7.1.3)

Module: `src/quantlab/operations/publisher.py`. CLI:

```bash
uv run quantlab prediction audit [--write] [--json]
uv run quantlab prediction list [--ledger forward|paper] [--grade GRADE] [--json]
uv run quantlab prediction verify --id <observation_or_prediction_id> [--json]
uv run quantlab prediction lineage --id <id> [--json]
```

## Shared publication semantics

Forward Signal (`forward.sqlite`) and Paper Trading Signal (`paper.sqlite`) share timing,
hash, confirmation and classification rules:

1. `computed_at` sampled after selection;
2. `payload_created_at`, `persistence_started_at`; immutable content hash;
3. write-once payload file with fsync;
4. DB transaction commit (paper row / forward observation row);
5. verification from a fresh read: DB content hash matches and payload file hash matches;
6. **only then** `persistence_confirmed_at` sampled from the real clock;
7. immutable confirmation record file + publisher SQLite table
   (`artifacts/predictions/publisher.sqlite`, write-once per ledger+prediction).

Classification (`classify_publication`):
* `TRUE_PROSPECTIVE` iff `source_data_available_at <= computed_at <= payload_created_at <=
  persistence_started_at <= persistence_confirmed_at < target_execution_time` and structural/
  weight/missing-data checks pass;
* `BACKFILLED` if confirmation is at/after the target open (strict boundary);
* `INVALID` for structural/timing violations (`computed_at < source_data_available_at`,
  missing confirmation/times, empty or invalid weights, missing-data/stale classification);
* missing-data classification: `DATA_READY | INSUFFICIENT_DATA | STALE_DATA`.

A bare `frozen_at = iso_ts()` column is NOT accepted as prospective proof. Failed
confirmation (file write/verify/crash/confirmation write) leaves the record UNVERIFIED /
INVALID; re-running the publisher returns `already_recorded_no_retroactive_upgrade` and can
never backfill confirmation.

## Proof grades (conservative, no retrospective upgrades)

| grade | meaning |
|---|---|
| `LEGACY_V1` | forward observation schema v1, preserved as-is |
| `LEGACY_V2` | forward observation schema v2 (`committed_at` rule), preserved as-is |
| `PERSISTENCE_CONFIRMED_V3` | v3 forward confirmation or publisher-confirmed paper publication with verified file+DB |
| `UNVERIFIED` | timing/content cannot be proven (e.g. bare `frozen_at`, unconfirmed v3, historical replay) |
| `INVALID` | structural/timing violation or failed hash/file check |

The existing 9 production `TRUE_PROSPECTIVE` observations remain `LEGACY_V2` (never upgraded).
Paper predictions imported read-only from them inherit the original grade
(`source_observation_id`); paper predictions generated in `FORWARD_PAPER` mode by the signal
engine are confirmed via the publisher; historical replay predictions are graded
`UNVERIFIED` with classification `HISTORICAL`.

## Audit / verify / lineage

* `audit` returns counts by grade and ledger, accepted true prospective count, entries with
  reasons, and writes `artifacts/predictions/audit/prediction_audit.{json,md}`.
* `verify` re-hashes payload files/DB rows, checks confirmation files and publisher hashes.
* `lineage` follows forward observation → publication confirmation → imported paper
  prediction → orders → trades → protocol link → publisher record.

Tests: `tests/unit/test_phase7_1_publisher.py` (6 tests) covering prospective/backfilled
cutoff, fault injection, no-retroactive-upgrade, legacy grade preservation, imported paper
lineage, and CLI.

## Independent review fixes

* Classification `INVALID` now implies `proof_grade=INVALID` when persistence was
  confirmed but timing/structure/weights violate rules; unconfirmed publication remains
  `UNVERIFIED` (never overclaimed).
* Paper publication validates target weights (finite, non-negative, sum within 1e-6 of 1;
  empty weights allowed only for index/theoretical benchmark strategies) and checks
  `started_at <= computed_at`.
* Forward v3 classification delegates timing/open-cutoff/weight rules to the shared
  `classify_publication` classifier (plus next-trading-day/cutoff checks).
* Crash between writing the confirmation file and inserting the publisher DB row is
  recovered idempotently with the *same* original confirmation time; mismatched existing
  confirmation files are refused (no overwrite, no upgrade).
* Read-only prediction CLI commands open the paper DB read-only (`immutable=1` when WAL is
  absent/empty) rather than creating/modifying a writable store.

## Round-2 review fixes

* Missing timing fields in `classify_publication` now return `proof_grade=INVALID`
  (never V3 on INVALID).
* `recover_orphan_confirmations` / `recover_orphan_confirmation_for_prediction` safely
  recover orphan confirmation files (validated against committed paper prediction hash,
  confirmed flag, timing; original confirmation time and stricter classification preserved;
  invalid files reported, never upgraded). Wired into `audit_predictions` by default,
  `verify_prediction` reporting (no mutation), and the signal-engine existing-prediction
  skip path.
* Read-only SQLite opens use `immutable=1` when WAL is absent/empty.
