"""Data center + read-only market query endpoints (backend filtered & paginated)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from quantlab.web.dependencies import get_ctx
from quantlab.web.schemas.models import DatasetOverviewResponse, Envelope, PagedResponse
from quantlab.web.services import data_center as svc
from quantlab.web.services.context import WorkspaceContext

router = APIRouter(tags=["data-center"])


@router.get("/data/overview", response_model=DatasetOverviewResponse)
@router.get("/datasets/overview", response_model=DatasetOverviewResponse, include_in_schema=False)
def data_overview(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.overview(ctx)


@router.get("/datasets", response_model=PagedResponse)
def datasets(
    q: str | None = Query(None, max_length=80),
    group: str | None = None,
    status: str | None = None,
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_datasets(ctx, q=q, group=group, status=status, limit=limit, offset=offset)


@router.get("/datasets/gaps", response_model=PagedResponse)
def dataset_gaps(
    dataset: str | None = Query(None, max_length=60),
    q: str | None = Query(None, max_length=80),
    limit: int = Query(50, ge=1, le=300),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.gaps(ctx, dataset=dataset, q=q, limit=limit, offset=offset)


@router.get("/datasets/quality", response_model=Envelope)
def dataset_quality(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.quality(ctx)


@router.get("/datasets/versions", response_model=PagedResponse)
def dataset_versions(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.versions(ctx, limit=limit, offset=offset)


@router.get("/datasets/versions/diff", response_model=Envelope)
def dataset_version_diff(
    from_version: str = Query(..., alias="from", min_length=3, max_length=64),
    to_version: str = Query(..., alias="to", min_length=3, max_length=64),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    try:
        return svc.version_diff(ctx, from_version, to_version)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail={"code": "version_not_found", "message": str(exc)}) from exc


@router.get("/datasets/failures", response_model=Envelope)
def dataset_failures(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.failures(ctx)


@router.get("/datasets/provider-latency", response_model=Envelope)
def provider_latency(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.provider_latency(ctx)


@router.get("/datasets/suspension-classification", response_model=Envelope)
def suspension_classification(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.suspension_classification(ctx)


@router.get("/datasets/{name}", response_model=Envelope)
def dataset_detail(name: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    if len(name) > 60 or not name.replace("_", "").isalnum():
        raise HTTPException(status_code=400, detail={"code": "invalid_dataset_name", "message": "invalid dataset name"})
    res = svc.dataset_detail(ctx, name)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "dataset_not_found", "message": f"dataset {name!r} not found"})
    return res


@router.get("/datasets/{name}/coverage", response_model=Envelope)
def dataset_coverage(name: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    if len(name) > 60 or not name.replace("_", "").isalnum():
        raise HTTPException(status_code=400, detail={"code": "invalid_dataset_name", "message": "invalid dataset name"})
    res = svc.dataset_coverage(ctx, name)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "dataset_not_found", "message": f"dataset {name!r} not found"})
    return res


@router.get("/market/stocks", response_model=PagedResponse)
def market_stocks(
    q: str | None = Query(None, max_length=40),
    exchange: str | None = Query(None, pattern="^(SH|SZ|BJ)$"),
    board: str | None = Query(None, pattern="^(main|chinext|star|bse)$"),
    industry: str | None = Query(None, max_length=80),
    sort: str = "symbol",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_stocks(ctx, q=q, exchange=exchange, board=board, industry=industry, sort=sort, limit=limit, offset=offset)


@router.get("/market/indexes", response_model=Envelope)
def market_indexes(ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    return svc.list_indexes(ctx)


@router.get("/market/stocks/{symbol}/bars", response_model=Envelope)
def market_stock_bars(
    symbol: str,
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(120, ge=1, le=500),
    offset: int = Query(0, ge=0),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    adjust: str = Query("none", pattern="^(none|qfq|hfq)$"),
    ma: str = Query("5,10,20,60", max_length=60),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    if not symbol.isdigit() or len(symbol) != 6:
        raise HTTPException(status_code=400, detail={"code": "invalid_symbol", "message": "symbol must be a 6-digit stock code"})
    try:
        wins = [int(x) for x in ma.split(",") if x.strip()]
    except ValueError as exc:
        raise HTTPException(status_code=400, detail={"code": "invalid_ma", "message": "ma must be comma-separated integers"}) from exc
    res = svc.stock_bars(ctx, symbol, start=start, end=end, limit=limit, offset=offset, order=order, adjust=adjust, ma_windows=wins)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "symbol_not_found", "message": f"no bars for symbol {symbol}"})
    return res


@router.get("/market/indexes/{symbol}/bars", response_model=Envelope)
def market_index_bars(
    symbol: str,
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(120, ge=1, le=500),
    offset: int = Query(0, ge=0),
    order: str = Query("desc", pattern="^(asc|desc)$"),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    if not symbol.isdigit() or len(symbol) != 6:
        raise HTTPException(status_code=400, detail={"code": "invalid_symbol", "message": "index symbol must be a 6-digit code"})
    res = svc.index_bars(ctx, symbol, start=start, end=end, limit=limit, offset=offset, order=order)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "index_not_found", "message": f"no bars for index {symbol}"})
    return res
