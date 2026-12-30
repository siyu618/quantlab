"""Alpha library endpoints: registered factors, factor detail/compare, phase6 alphas."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from quantlab.web.dependencies import get_ctx
from quantlab.web.schemas.models import (
    Envelope,
    FactorCompareResponse,
    FactorDetailResponse,
    PagedResponse,
)
from quantlab.web.services import factors as svc
from quantlab.web.services.context import WorkspaceContext

router = APIRouter(tags=["alpha-library"])


@router.get("/factors", response_model=PagedResponse)
def factors(
    q: str | None = Query(None, max_length=80),
    family: str | None = Query(None, max_length=80),
    lifecycle: str | None = Query(None, max_length=60),
    quality: str | None = Query(None, max_length=40),
    sort: str = "factor_id",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_factors(ctx, q=q, family=family, lifecycle=lifecycle, quality=quality, sort=sort, limit=limit, offset=offset)


@router.get("/factors/compare", response_model=FactorCompareResponse)
def compare_factors(
    ids: str = Query(..., description="comma-separated factor ids (2..5)"),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    id_list = [x.strip() for x in ids.split(",") if x.strip()]
    if len(id_list) < 2:
        raise HTTPException(status_code=400, detail={"code": "invalid_compare_request", "message": "provide 2..5 factor ids"})
    if len(id_list) > 5:
        raise HTTPException(status_code=400, detail={"code": "too_many_factors", "message": "compare supports at most 5 factors"})
    return svc.compare_factors(ctx, id_list)


@router.get("/factors/{factor_id}", response_model=FactorDetailResponse)
def factor_detail(factor_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    if len(factor_id) > 120:
        raise HTTPException(status_code=400, detail={"code": "invalid_factor_id", "message": "factor id too long"})
    res = svc.get_factor(ctx, factor_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "factor_not_found", "message": f"factor {factor_id!r} not found"})
    return res


@router.get("/alphas", response_model=PagedResponse)
def alphas(
    q: str | None = Query(None, max_length=80),
    status: str | None = None,
    family: str | None = None,
    sort: str = "alpha_id",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_alphas(ctx, q=q, status=status, family=family, sort=sort, limit=limit, offset=offset)


@router.get("/alphas/{alpha_id}", response_model=Envelope)
def alpha_detail(alpha_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    res = svc.list_alphas(ctx, q=alpha_id, limit=200)
    item = next((x for x in res.get("items", []) if x["alpha_id"] == alpha_id), None)
    if item is None:
        raise HTTPException(status_code=404, detail={"code": "alpha_not_found", "message": f"alpha {alpha_id!r} not found"})
    return {**res, "items": [item], "n_items": 1, "total": 1, "alpha": item}
