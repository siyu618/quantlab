"""Paper trading endpoints: accounts, positions, orders, trades, ledger, attribution, risk."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from quantlab.web.dependencies import get_ctx
from quantlab.web.schemas.models import (
    AccountDetailResponse,
    Envelope,
    OrderDetailResponse,
    PagedResponse,
)
from quantlab.web.serializers.common import to_csv
from quantlab.web.services import paper as svc
from quantlab.web.services.context import WorkspaceContext

router = APIRouter(tags=["paper"])

# Dedicated CSV export uses a fixed safe row cap (JSON pagination keeps its own limit contract).
POSITION_CSV_ROW_CAP = 10000
POSITION_CSV_COLUMNS = [
    ("account_id", "account_id"), ("symbol", "symbol"), ("name", "name"), ("industry", "industry"),
    ("total_quantity", "total_quantity"), ("available_quantity", "available_quantity"), ("frozen_quantity", "frozen_quantity"),
    ("average_cost_cny", "average_cost_cny"), ("last_price_cny", "last_price_cny"), ("market_value_cny", "market_value_cny"),
    ("actual_weight", "actual_weight"), ("unrealized_pnl_cny", "unrealized_pnl_cny"), ("unrealized_pnl_pct", "unrealized_pnl_pct"),
    ("holding_days", "holding_days"), ("entry_date", "entry_date"), ("valuation_status", "valuation_status"),
    ("suspension_status", "suspension_status"), ("stale_days", "stale_days"), ("layer", "layer"),
]


@router.get("/benchmark-check", response_model=Envelope)
def benchmark_check(date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    """Derived v2 benchmark check (read-only; ORIGINAL stored placeholder rows preserved)."""
    from quantlab.web.serializers.common import envelope
    from quantlab.web.services.benchmark import SOURCE as BM_SOURCE
    from quantlab.web.services.benchmark import get_benchmark_view

    return envelope(ctx, get_benchmark_view(ctx, date=date), source=BM_SOURCE, as_of=date)


@router.get("/execution-audit", response_model=Envelope)
def execution_audit(
    date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    account_id: str | None = None,
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    """Independent execution audit (V1/V2 fields, fees, abnormal fills, high/low post-trade only)."""
    from quantlab.web.serializers.common import envelope
    from quantlab.web.services.execution import SOURCE as EX_SOURCE
    from quantlab.web.services.execution import get_execution_audit

    return envelope(ctx, get_execution_audit(ctx, date=date, account_id=account_id), source=EX_SOURCE, as_of=date)


@router.get("/accounts", response_model=PagedResponse)
def accounts(
    account_type: str | None = None,
    status: str | None = None,
    portfolio: str | None = Query(None, pattern="^(tradable|benchmark)$"),
    q: str | None = Query(None, max_length=80),
    sort: str = "account_id",
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_accounts(ctx, account_type=account_type, status=status, q=q, portfolio=portfolio, sort=sort, limit=limit, offset=offset)


@router.get("/accounts/{account_id}", response_model=AccountDetailResponse)
def account_detail(account_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    res = svc.get_account(ctx, account_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "account_not_found", "message": f"account {account_id!r} not found"})
    return res


def _positions_impl(ctx: WorkspaceContext, **kw: Any) -> dict[str, Any]:
    return svc.list_positions(ctx, **kw)


@router.get("/accounts/{account_id}/positions")
def account_positions(
    account_id: str,
    q: str | None = Query(None, max_length=80),
    industry: str | None = None,
    profit: str | None = Query(None, pattern="^(positive|negative)$"),
    valuation_status: str | None = None,
    frozen: bool | None = None,
    include_zero: bool = False,
    sort: str = "symbol",
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    format: str = Query("json", pattern="^(json|csv)$"),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> Any:
    acc = svc.get_account(ctx, account_id)
    if acc is None:
        raise HTTPException(status_code=404, detail={"code": "account_not_found", "message": f"account {account_id!r} not found"})
    if format == "csv":
        if not all(ch.isalnum() or ch in "-_" for ch in account_id) or len(account_id) > 40:
            raise HTTPException(status_code=400, detail={"code": "invalid_account_id", "message": "account id contains unsupported characters"})
        res = svc.list_positions(ctx, account_id=account_id, q=q, industry=industry, profit=profit, valuation_status=valuation_status, frozen=frozen, include_zero=include_zero, sort=sort, limit=POSITION_CSV_ROW_CAP, offset=0)
        csv_text = to_csv(POSITION_CSV_COLUMNS, res.get("items", []))
        truncated = int(res.get("total") or 0) > len(res.get("items", []))
        return Response(content=csv_text, media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": f'attachment; filename="positions_{account_id}.csv"', "X-Data-Mode": ctx.mode,
            "X-Export-Row-Cap": str(POSITION_CSV_ROW_CAP), "X-Export-Rows": str(len(res.get("items", []))),
            "X-Export-Truncated": "true" if truncated else "false",
        })
    return svc.list_positions(ctx, account_id=account_id, q=q, industry=industry, profit=profit, valuation_status=valuation_status, frozen=frozen, include_zero=include_zero, sort=sort, limit=limit, offset=offset)


@router.get("/positions", response_model=PagedResponse)
def positions(
    account_id: str | None = None,
    q: str | None = Query(None, max_length=80),
    industry: str | None = None,
    profit: str | None = Query(None, pattern="^(positive|negative)$"),
    valuation_status: str | None = None,
    frozen: bool | None = None,
    include_zero: bool = False,
    sort: str = "account_id",
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    format: str = Query("json", pattern="^(json|csv)$"),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> Any:
    if format == "csv":
        res = svc.list_positions(ctx, account_id=account_id, q=q, industry=industry, profit=profit, valuation_status=valuation_status, frozen=frozen, include_zero=include_zero, sort=sort, limit=POSITION_CSV_ROW_CAP, offset=0)
        csv_text = to_csv(POSITION_CSV_COLUMNS, res.get("items", []))
        truncated = int(res.get("total") or 0) > len(res.get("items", []))
        return Response(content=csv_text, media_type="text/csv; charset=utf-8", headers={
            "Content-Disposition": 'attachment; filename="positions.csv"', "X-Data-Mode": ctx.mode,
            "X-Export-Row-Cap": str(POSITION_CSV_ROW_CAP), "X-Export-Rows": str(len(res.get("items", []))),
            "X-Export-Truncated": "true" if truncated else "false",
        })
    return svc.list_positions(ctx, account_id=account_id, q=q, industry=industry, profit=profit, valuation_status=valuation_status, frozen=frozen, include_zero=include_zero, sort=sort, limit=limit, offset=offset)


@router.get("/accounts/{account_id}/performance", response_model=Envelope)
def account_performance(
    account_id: str,
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    range: str | None = Query(None, pattern="^(1M|3M|6M|1Y|YTD|ALL)$"),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    res = svc.performance(ctx, account_id, start=start, end=end, range_=range)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "account_not_found", "message": f"account {account_id!r} not found"})
    return res


@router.get("/accounts/{account_id}/attribution", response_model=Envelope)
def account_attribution(
    account_id: str,
    date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    res = svc.attribution(ctx, account_id=account_id, date=date)
    if not res.get("available") or not any(a["account_id"] == account_id for a in res.get("accounts", [])):
        raise HTTPException(status_code=404, detail={"code": "account_not_found", "message": f"account {account_id!r} not found"})
    return res


@router.get("/accounts/{account_id}/risk", response_model=Envelope)
def account_risk(
    account_id: str,
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.risk(ctx, account_id=account_id, start=start, end=end, latest_only=True, limit=10)


@router.get("/accounts/{account_id}/ledger", response_model=PagedResponse)
def account_ledger(
    account_id: str,
    event_type: str | None = None,
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_ledger(ctx, account_id=account_id, event_type=event_type, start=start, end=end, limit=limit, offset=offset)


@router.get("/orders", response_model=PagedResponse)
def orders(
    account_id: str | None = None,
    status: str | None = None,
    side: str | None = Query(None, pattern="^(BUY|SELL)$"),
    symbol: str | None = Query(None, pattern=r"^\d{6}$"),
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    q: str | None = Query(None, max_length=80),
    sort: str = "-trading_date",
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_orders(ctx, account_id=account_id, status=status, side=side, symbol=symbol, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset)


@router.get("/orders/{order_id}", response_model=OrderDetailResponse)
def order_detail(order_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    if len(order_id) > 128:
        raise HTTPException(status_code=400, detail={"code": "invalid_order_id", "message": "order id too long"})
    res = svc.get_order(ctx, order_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "order_not_found", "message": f"order {order_id!r} not found"})
    return res


@router.get("/trades", response_model=PagedResponse)
def trades(
    account_id: str | None = None,
    side: str | None = Query(None, pattern="^(BUY|SELL)$"),
    symbol: str | None = Query(None, pattern=r"^\d{6}$"),
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    q: str | None = Query(None, max_length=80),
    sort: str = "-trading_date",
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_trades(ctx, account_id=account_id, side=side, symbol=symbol, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset)


@router.get("/ledger", response_model=PagedResponse)
def ledger(
    account_id: str | None = None,
    event_type: str | None = None,
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    q: str | None = Query(None, max_length=80),
    sort: str = "-trading_date",
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_ledger(ctx, account_id=account_id, event_type=event_type, start=start, end=end, q=q, sort=sort, limit=limit, offset=offset)


@router.get("/reconciliation", response_model=Envelope)
def reconciliation(account_id: str | None = None, date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"), ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    res = svc.list_ledger(ctx, account_id=account_id, limit=1, include_reconciliation=True)
    from quantlab.web.services.reconciliation import SOURCE as REC_SOURCE
    from quantlab.web.services.reconciliation import get_reconciliation_view

    indep = get_reconciliation_view(ctx, date=date)
    accounts = indep.get("accounts") or {}
    if account_id and account_id in accounts:
        scoped = {account_id: accounts[account_id]}
    else:
        scoped = accounts
    return {**res, "items": [], "reconciliation": res.get("reconciliation", []),
            "independent": {**indep, "accounts": scoped}, "independent_source": REC_SOURCE}


@router.get("/attribution", response_model=Envelope)
def attribution(
    account_id: str | None = None,
    date: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    limit: int = Query(30, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.attribution(ctx, account_id=account_id, date=date, limit=limit, offset=offset)


@router.get("/risk", response_model=Envelope)
def risk(
    account_id: str | None = None,
    start: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    end: str | None = Query(None, pattern=r"^\d{4}-\d{2}-\d{2}$"),
    latest_only: bool = False,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.risk(ctx, account_id=account_id, start=start, end=end, limit=limit, offset=offset, latest_only=latest_only)
