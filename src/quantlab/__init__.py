"""quantlab: AI-native quantitative research workspace (Phase 1)."""

__version__ = "0.1.0"

# Capture the loaded-process runtime identity at interpreter startup (before any CLI/web
# command runs) so it can never lazily pick up a newer git HEAD on the first request.
try:  # pragma: no cover - import-time side effect intentionally minimal
    from quantlab.operations.runtime_identity import process_identity as _capture_process_identity

    _capture_process_identity()
except Exception:  # noqa: BLE001
    pass
