# Forward Protocol v3 — Persistence-Time Proof

Code: `src/quantlab/forward/protocol_v3.py`, audit/hash in `observation.py`. Existing v1/v2 records are never modified or upgraded; v3 adds a protocol version and proof level (`V1_LEGACY`, v2 commit timestamp, `V3_PERSISTENCE_CONFIRMED`, `V3_PERSISTENCE_UNCONFIRMED`).

## Two-phase publish
1. Compute prediction (real `started_at`, `computed_at` after selection). Payload content includes `payload_created_at`, `persistence_started_at`, `source_data_available_at`, `data_available_at`, `data_cutoff`, `signal_date`, `target_execution_date`, `target_execution_time`, target weights/scores, universe/cost/rules, `provenance: "UNCONFIRMED"`, `proof_level: "V3_PERSISTENCE_UNCONFIRMED"`; immutable hash covers pre-confirmation fields (not the confirmation time).
2. Write write-once payload file (atomic + fsync). Existing orphan payload from a prior crash is never confirmed — returns `orphan_payload_unconfirmed_no_backfill`.
3. Insert observation row committed to SQLite with provisional `provenance=INCONCLUSIVE`; commit; verify row from a fresh connection and re-verify file sha256 + fsync directory.
4. Sample `persistence_confirmed_at` from the real clock **after** commit. Compute final provenance: `TRUE_PROSPECTIVE` iff `source_data_available_at <= computed_at <= persistence_confirmed_at < target_execution_time` plus valid cutoff/signal/target/weights/phase ordering; `BACKFILLED` if confirmed at/after open (strict boundary equal is not prospective); `INVALID` structural violation; `INCONCLUSIVE` if confirmation failed/interrupted/crash.
5. Write immutable `publications/<observation_id>.json` confirmation and append `publication_confirmations` + `publication_events` DB rows; update observation provenance proof level in the same transaction. If crash occurs before confirmation, record stays `INCONCLUSIVE` forever; reruns never backfill confirmation.

## Audit
`forward audit` validates immutable hashes, payload presence, DB/payload consistency, confirmation file/hash, timestamp ordering, proof rules, orphan prediction files, and unconfirmed records (flagged INVALID/INCONCLUSIVE, never counted as prospective). Existing 9 v2 true-prospective records are untouched and audited under original strict committed_at rule; new CLI `forward generate` defaults to `--protocol v3`.
