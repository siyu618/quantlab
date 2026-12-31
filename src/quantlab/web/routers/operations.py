"""Operations, health, scheduler, backups, parity, logs and search endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from quantlab.web.dependencies import get_ctx
from quantlab.web.schemas.models import (
    BackupsResponse,
    Envelope,
    HealthResponse,
    OperationsOverviewResponse,
    PagedResponse,
    ParityResponse,
    SchedulerResponse,
    SearchResponse,
)
from quantlab.web.services import operations as svc
from quantlab.web.services import ops as ops_svc
from quantlab.web.services import search as search_svc
from quantlab.web.services.context import WorkspaceContext

router = APIRouter(tags=["operations"])


@router.get("/operations", response_model=OperationsOverviewResponse)
@router.get("/operations/overview", response_model=OperationsOverviewResponse)
def operations_overview(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.overview(ctx)


@router.get("/operations/daily-runs", response_model=PagedResponse)
def daily_runs(
    status: str | None = None,
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    q: str | None = Query(None, max_length=80),
    sort: str = "-trading_date",
    limit: int = Query(30, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.daily_runs(ctx, status=status, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset)


@router.get("/operations/daily-runs/{run_id}", response_model=Envelope)
def daily_run_detail(run_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    if len(run_id) > 160:
        raise HTTPException(status_code=400, detail={"code": "invalid_run_id", "message": "run id too long"})
    res = svc.daily_run_detail(ctx, run_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "run_not_found", "message": f"daily run {run_id!r} not found"})
    return res


@router.get("/operations/scheduler", response_model=SchedulerResponse)
@router.get("/scheduler", response_model=SchedulerResponse)
def scheduler(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.scheduler(ctx)


@router.get("/operations/logs", response_model=PagedResponse)
@router.get("/logs", response_model=PagedResponse, include_in_schema=False)
def logs(
    q: str | None = Query(None, max_length=120),
    level: str | None = None,
    component: str | None = None,
    event: str | None = None,
    trace_id: str | None = None,
    run_id: str | None = None,
    sort: str = "-ts",
    limit: int = Query(50, ge=1, le=300),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.logs_list(ctx, q=q, level=level, component=component, event=event, trace_id=trace_id, run_id=run_id, sort=sort, limit=limit, offset=offset)


@router.get("/operations/trace/{trace_id}", response_model=Envelope)
@router.get("/trace/{trace_id}", response_model=Envelope, include_in_schema=False)
def trace(trace_id: str, limit: int = Query(500, ge=1, le=2000), ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.trace(ctx, trace_id, limit=limit)


@router.get("/health", response_model=HealthResponse)
@router.get("/operations/health", response_model=HealthResponse, include_in_schema=False)
def health(section: str = Query("all", pattern="^(all|data|forward|paper|scheduler|account)$"), ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.health(ctx, section)


@router.get("/backups", response_model=BackupsResponse)
@router.get("/operations/backups", response_model=BackupsResponse, include_in_schema=False)
def backups(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.backups(ctx)


@router.get("/parity", response_model=ParityResponse)
@router.get("/operations/parity", response_model=ParityResponse, include_in_schema=False)
def parity(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.parity(ctx)



@router.get("/ops/overview", response_model=Envelope)
def ops_overview(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return ops_svc.ops_snapshot(ctx)


@router.get("/ops/runtime", response_model=Envelope)
def ops_runtime(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return ops_svc.runtime_identity(ctx)


@router.get("/ops/daily", response_model=Envelope)
def ops_daily(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return ops_svc.daily_operations(ctx)


@router.get("/ops/integrity", response_model=Envelope)
def ops_integrity(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return ops_svc.data_integrity(ctx)


@router.get("/ops/forward-tracks", response_model=Envelope)
def ops_forward_tracks(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return ops_svc.forward_tracks(ctx)


@router.get("/ops/manifests", response_model=Envelope)
def ops_manifests(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return ops_svc.manifests(ctx)


@router.get("/search", response_model=SearchResponse)
def search(
    q: str = Query(..., min_length=1, max_length=120),
    types: str | None = Query(None, max_length=300),
    limit: int = Query(5, ge=1, le=20),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    type_list = [x.strip() for x in types.split(",") if x.strip()] if types else None
    return search_svc.search(ctx, q, types=type_list, limit=limit)
