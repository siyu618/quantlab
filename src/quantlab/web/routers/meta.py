"""Meta/context and overview endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Query

from quantlab.web.config import MODE_LABELS, MODES, REPLAY_WINDOWS
from quantlab.web.dependencies import get_ctx
from quantlab.web.schemas.models import Envelope, MetaContextResponse, OverviewResponse
from quantlab.web.serializers.common import envelope
from quantlab.web.services import overview as overview_svc
from quantlab.web.services.context import WorkspaceContext

router = APIRouter(tags=["meta"])


@router.get("/meta/context", response_model=MetaContextResponse)
def meta_context(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    cfg = ctx.mode_ctx.config
    modes = []
    for m in MODES:
        info = dict(MODE_LABELS[m])
        info.update({"mode": m, "replay_window": ctx.replay_window if m == "HISTORICAL_REPLAY" else None})
        modes.append(info)
    system_state = None
    sections = None
    try:
        from quantlab.web.services.operations import quick_system_state

        h = quick_system_state(ctx)
        system_state = h.get("overall_state")
        sections = h.get("sections")
    except Exception:  # noqa: BLE001
        pass
    try:
        from importlib.metadata import version

        ver = version("quantlab")
    except Exception:  # noqa: BLE001
        ver = "0.1.0"
    payload = {
        "default_mode": cfg.default_mode,
        "modes": modes,
        "replay_windows": list(REPLAY_WINDOWS),
        "calendar_today_cst": ctx.market_today_cst(),
        "data_updated_at": ctx.warehouse_meta().get("data_updated_at"),
        "latest_index_date": ctx.latest_index_date(),
        "artifact_version": ctx.fingerprint,
        "system_state": system_state,
        "system_state_sections": sections,
        "server_version": ver,
        "read_only_enforced": True,
        "active_mode": ctx.mode,
        "active_replay_window": ctx.replay_window,
    }
    return envelope(ctx, payload, source="web workspace meta", as_of=ctx.latest_complete_trading_day())


@router.get("/meta/schemas", response_model=Envelope)
def meta_schemas(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    from quantlab.operations.webapi import DOMAIN_SCHEMAS, NULL_SEMANTICS

    return envelope(ctx, {"domains": DOMAIN_SCHEMAS, "null_semantics": NULL_SEMANTICS, "units": {"money": "CNY", "ratios": "decimal fraction (0.01 = 1%)", "dates": "YYYY-MM-DD", "timestamps": "UTC ISO-8601 Z", "market_timezone": "Asia/Shanghai"}}, source="quantlab.operations.webapi")


@router.get("/meta/cache", response_model=Envelope)
def meta_cache(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return envelope(ctx, {
        "stats": ctx.cache.snapshot_stats(),
        "ttl_s": ctx.mode_ctx.config.cache_ttl_s,
        "maxsize": ctx.cache.maxsize,
        "key_dimensions": ["data_mode", "replay_window", "warehouse_data_version/data_signature", "paper_db_signature", "forward_db_signature", "artifact_signature", "endpoint", "query_params (time_range/filters/pagination)"],
        "invalidation": "source DB/artifact signature (mtime/size incl. -wal/-shm) and data version are part of every cache key; writes to sources invalidate cached responses automatically",
    }, source="in-process TTL cache")


@router.get("/overview", response_model=OverviewResponse)
def get_overview(
    range: str = Query("3M", pattern="^(1M|3M|6M|1Y|YTD|ALL)$"),
    accounts: str | None = Query(None, description="optional comma-separated account ids"),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    ids = [x.strip() for x in accounts.split(",") if x.strip()] if accounts else None
    return overview_svc.overview(ctx, range_=range, account_ids=ids)
