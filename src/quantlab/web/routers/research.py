"""Research center + experiments endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from quantlab.web.dependencies import get_ctx
from quantlab.web.schemas.models import (
    Envelope,
    ExperimentCompareResponse,
    PagedResponse,
    ResearchSummaryResponse,
)
from quantlab.web.services import experiments as exp_svc
from quantlab.web.services import forward as forward_svc
from quantlab.web.services import research as svc
from quantlab.web.services.context import WorkspaceContext

router = APIRouter(tags=["research"])


@router.get("/research", response_model=ResearchSummaryResponse)
def research_summary(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    fwd_metrics = None
    try:
        if ctx.mode == "DEMO":
            fwd_metrics = {"pending": 1, "waiting_for_data": 1}
        elif ctx.mode_ctx.forward_db.exists():
            fwd_metrics = forward_svc.summary(ctx).get("metrics")
    except Exception:  # noqa: BLE001
        fwd_metrics = None
    return svc.summary(ctx, forward_metrics=fwd_metrics)


@router.get("/research/studies", response_model=PagedResponse)
def studies(
    q: str | None = Query(None, max_length=80),
    status: str | None = None,
    origin: str | None = None,
    sort: str = "-updated_at",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_studies(ctx, q=q, status=status, origin=origin, sort=sort, limit=limit, offset=offset)


@router.get("/research/studies/{study_id}", response_model=Envelope)
def study_detail(study_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    res = svc.get_study(ctx, study_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "study_not_found", "message": f"study {study_id!r} not found"})
    return res


@router.get("/research/hypotheses", response_model=PagedResponse)
def hypotheses(
    q: str | None = Query(None, max_length=80),
    status: str | None = None,
    refuted: bool | None = None,
    sort: str = "-updated_at",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_hypotheses(ctx, q=q, status=status, refuted=refuted, sort=sort, limit=limit, offset=offset)


@router.get("/research/hypotheses/{hypothesis_id}", response_model=Envelope)
def hypothesis_detail(hypothesis_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    res = svc.get_hypothesis(ctx, hypothesis_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "hypothesis_not_found", "message": f"hypothesis {hypothesis_id!r} not found"})
    return res


@router.get("/hypotheses", response_model=PagedResponse, include_in_schema=False)
def hypotheses_alias(
    q: str | None = Query(None, max_length=80), status: str | None = None, refuted: bool | None = None,
    sort: str = "-updated_at", limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_hypotheses(ctx, q=q, status=status, refuted=refuted, sort=sort, limit=limit, offset=offset)


@router.get("/research/gaps", response_model=PagedResponse)
def research_gaps(
    q: str | None = Query(None, max_length=80),
    gap_type: str | None = None,
    status: str | None = None,
    sort: str = "-priority_score",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_gaps(ctx, q=q, gap_type=gap_type, status=status, sort=sort, limit=limit, offset=offset)


@router.get("/gaps", response_model=PagedResponse, include_in_schema=False)
def gaps_alias(
    q: str | None = Query(None, max_length=80), gap_type: str | None = None, status: str | None = None,
    sort: str = "-priority_score", limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_gaps(ctx, q=q, gap_type=gap_type, status=status, sort=sort, limit=limit, offset=offset)


@router.get("/research/gaps/{gap_id}", response_model=Envelope)
def research_gap_detail(gap_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    res = svc.get_gap(ctx, gap_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "gap_not_found", "message": f"gap {gap_id!r} not found"})
    return res


@router.get("/research/memory", response_model=PagedResponse)
@router.get("/memory", response_model=PagedResponse, include_in_schema=False)
def memory(
    q: str | None = Query(None, max_length=80),
    kind: str | None = None,
    stage: str | None = None,
    factor: str | None = None,
    limit: int = Query(30, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_memory(ctx, q=q, kind=kind, stage=stage, factor=factor, limit=limit, offset=offset)


@router.get("/research/memory/{memory_id}", response_model=Envelope)
def memory_detail(memory_id: int, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    res = svc.get_memory(ctx, memory_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "memory_not_found", "message": f"memory {memory_id} not found"})
    return res


@router.get("/research/reviews", response_model=PagedResponse)
def reviews(
    q: str | None = Query(None, max_length=80),
    stage: str | None = None,
    verdict: str | None = None,
    source_type: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_reviews(ctx, q=q, stage=stage, verdict=verdict, source_type=source_type, limit=limit, offset=offset)


@router.get("/research/reviews/{review_id}", response_model=Envelope)
def review_detail(review_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    res = svc.review_by_id(ctx, review_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "review_not_found", "message": f"review {review_id!r} not found"})
    return res


@router.get("/research/ledger", response_model=Envelope)
def research_ledger(limit: int = Query(50, ge=1, le=300), offset: int = Query(0, ge=0), ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.trial_ledger(ctx, limit=limit, offset=offset)


# ------------------------------------------------------------- experiments

@router.get("/experiments", response_model=PagedResponse)
def experiments(
    q: str | None = Query(None, max_length=100),
    layer: str | None = Query(None, pattern="^(HISTORICAL_EXPLORATORY|HISTORICAL_VALIDATION)$"),
    strategy: str | None = None,
    data_version: str | None = None,
    sort: str = "-created_at",
    limit: int = Query(30, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return exp_svc.list_experiments(ctx, q=q, layer=layer, strategy=strategy, data_version=data_version, sort=sort, limit=limit, offset=offset)


@router.get("/experiments/compare", response_model=ExperimentCompareResponse)
def compare_experiments(
    ids: str = Query(..., description="comma-separated run ids (2..6)"),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    id_list = [x.strip() for x in ids.split(",") if x.strip()]
    if len(id_list) < 2:
        raise HTTPException(status_code=400, detail={"code": "invalid_compare_request", "message": "provide 2..6 experiment run ids"})
    if len(id_list) > 6:
        raise HTTPException(status_code=400, detail={"code": "too_many_experiments", "message": "compare supports at most 6 runs"})
    return exp_svc.compare_experiments(ctx, id_list)


@router.get("/experiments/{run_id}", response_model=Envelope)
def experiment_detail(run_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    if len(run_id) > 160:
        raise HTTPException(status_code=400, detail={"code": "invalid_run_id", "message": "run id too long"})
    res = exp_svc.get_experiment(ctx, run_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "experiment_not_found", "message": f"experiment {run_id!r} not found"})
    return res
