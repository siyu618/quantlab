"""Forward validation endpoints (signal observation ledger, strictly separate from paper accounts)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from quantlab.web.dependencies import get_ctx
from quantlab.web.schemas.models import (
    Envelope,
    ForwardObservationDetailResponse,
    ForwardPerformanceResponse,
    ForwardSummaryResponse,
    PagedResponse,
)
from quantlab.web.services import forward as svc
from quantlab.web.services.context import WorkspaceContext

router = APIRouter(tags=["forward"])


@router.get("/forward", response_model=ForwardSummaryResponse)
@router.get("/forward/summary", response_model=ForwardSummaryResponse)
def forward_summary(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.summary(ctx)


@router.get("/forward/tracks", response_model=Envelope)
def forward_tracks(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    from quantlab.web.services import ops as ops_svc

    return ops_svc.forward_tracks(ctx)


@router.get("/forward/strategies", response_model=Envelope)
def forward_strategies(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    res = svc.summary(ctx)
    return {**res, "metrics": res.get("metrics"), "strategies": res.get("strategies", [])}


@router.get("/forward/observations", response_model=PagedResponse)
def forward_observations(
    provenance: str | None = Query(None, pattern="^(TRUE_PROSPECTIVE|BACKFILLED|INCONCLUSIVE|INVALID)$"),
    strategy_id: str | None = Query(None, max_length=120),
    status: str | None = Query(None, max_length=40),
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    q: str | None = Query(None, max_length=80),
    sort: str = "-target_execution_date",
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.observations(ctx, provenance=provenance, strategy_id=strategy_id, status=status, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset)


@router.get("/forward/observations/{observation_id}", response_model=ForwardObservationDetailResponse)
def forward_observation_detail(observation_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    if len(observation_id) > 128:
        raise HTTPException(status_code=400, detail={"code": "invalid_observation_id", "message": "observation id too long"})
    res = svc.observation_detail(ctx, observation_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "observation_not_found", "message": f"observation {observation_id!r} not found"})
    return res


@router.get("/forward/performance", response_model=ForwardPerformanceResponse)
def forward_performance(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.performance(ctx)
