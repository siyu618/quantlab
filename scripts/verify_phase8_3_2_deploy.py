"""Read-only pre/post verification for a Phase 8.3.2 local deployment.

Checks the running QuantLab web service on an isolated/production local port:
runtime identity vs Git HEAD vs frontend build, consistency state, key APIs, and
that production SQLite database bytes (paper/forward/daily observation) are
unchanged before/after the verification.  Never writes any database and never
stops/starts processes.

Run:
  uv run python scripts/verify_phase8_3_2_deploy.py --port 8787 --json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace


def _sha(p: Path) -> dict[str, object] | None:
    if not p.exists():
        return None
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    st = p.stat()
    return {"sha256": h.hexdigest(), "bytes": st.st_size, "mtime_ns": st.st_mtime_ns}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=8787)
    ap.add_argument("--data-dir", default="data")
    ap.add_argument("--artifacts-dir", default="artifacts")
    ap.add_argument("--expect-commit", default="")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    from quantlab.config import Settings
    from quantlab.operations.deployment import doctor, status, verify
    from quantlab.operations.runtime_identity import compute_runtime_identity

    settings = Settings(data_dir=Path(args.data_dir), artifacts_dir=Path(args.artifacts_dir))
    store = SimpleNamespace(settings=settings)
    arts = Path(settings.artifacts_dir)
    dbs = {
        "paper": arts / "paper" / "paper.sqlite",
        "forward": arts / "forward" / "forward.sqlite",
        "daily_observation": arts / "paper" / "daily_observation" / "daily.sqlite",
    }
    before = {k: _sha(p) for k, p in dbs.items()}
    ver = verify(store, port=args.port)
    st = status(store, port=args.port)
    doc = doctor(store, port=args.port)
    local_identity = compute_runtime_identity(store)
    after = {k: _sha(p) for k, p in dbs.items()}
    unchanged = before == after
    remote = ver.get("runtime_remote") or {}
    checks = {
        "service_reachable": bool(ver.get("ok")),
        "smoke_ok": bool((ver.get("smoke") or {}).get("ok")),
        "service_is_quantlab": bool((st.get("service") or {}).get("is_quantlab")),
        "remote_runtime_known": bool(remote.get("process_start_commit")),
        "remote_consistency_state": remote.get("consistency_state"),
        "remote_consistent": remote.get("consistency_state") == "CONSISTENT",
        "frontend_matches_backend": bool(remote.get("frontend_build_commit") and remote.get("frontend_build_commit") == remote.get("source_head_commit")),
        "expected_commit": args.expect_commit or None,
        "expected_commit_matches": (not args.expect_commit) or remote.get("process_start_commit") == args.expect_commit,
        "database_bytes_unchanged": unchanged,
        "local_consistency_state": local_identity.get("consistency_state"),
        "deploy_lock_free": not (st.get("lock") or {}).get("locked"),
    }
    ok = bool(
        checks["service_reachable"] and checks["smoke_ok"] and checks["service_is_quantlab"]
        and checks["remote_runtime_known"] and checks["remote_consistent"] and checks["frontend_matches_backend"]
        and checks["expected_commit_matches"] and checks["database_bytes_unchanged"]
    )
    out = {
        "schema": "quantlab.phase8_3_2_deploy_verify.v1",
        "port": args.port,
        "ok": ok,
        "checks": checks,
        "runtime_remote": {k: remote.get(k) for k in ("code_version", "process_start_commit", "source_head_commit", "frontend_build_commit", "consistency_state", "restart_required", "warnings", "build_id", "data_version", "execution_model_version")} if remote else None,
        "runtime_local": {k: local_identity.get(k) for k in ("code_version", "consistency_state", "warnings")},
        "deployment": {"current": st.get("current"), "previous_release_id": st.get("previous_release_id"), "last_deploy": st.get("last_deploy")},
        "doctor_ok": doc.get("ok"),
        "database_hashes": {k: (v or {}).get("sha256") if v else None for k, v in before.items()},
        "note": "read-only verification; database bytes/mtimes unchanged before/after; no processes stopped or started",
    }
    if args.json:
        print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True, default=str))
    else:
        print(f"verify port={args.port} ok={ok} state={checks['remote_consistency_state']} commit={str(remote.get('process_start_commit') or '')[:12]} frontend={str(remote.get('frontend_build_commit') or '')[:12]}")
        for k, v in checks.items():
            print(f"  {k}: {v}")
        if remote.get("warnings"):
            for w in remote["warnings"]:
                print(f"  WARN: {w}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
