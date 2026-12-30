"""Papers & replication endpoints (controlled document ID PDF access only)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from quantlab.web.dependencies import get_ctx
from quantlab.web.schemas.models import PagedResponse, PaperDetailResponse
from quantlab.web.services import papers as svc
from quantlab.web.services.context import WorkspaceContext

router = APIRouter(tags=["papers"])


@router.get("/papers", response_model=PagedResponse)
def papers(
    q: str | None = Query(None, max_length=100),
    status: str | None = None,
    topic: str | None = None,
    sort: str = "paper_id",
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    return svc.list_papers(ctx, q=q, status=status, topic=topic, sort=sort, limit=limit, offset=offset)


@router.get("/papers/{paper_id}", response_model=PaperDetailResponse)
def paper_detail(paper_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> dict[str, Any]:
    if len(paper_id) > 120 or any(ch in paper_id for ch in ("/", "\\", "..", "\x00")):
        raise HTTPException(status_code=400, detail={"code": "invalid_paper_id", "message": "invalid paper/document id"})
    res = svc.get_paper(ctx, paper_id)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "paper_not_found", "message": f"paper {paper_id!r} not found"})
    return res


@router.get("/papers/{paper_id}/evidence", response_model=PagedResponse)
def paper_evidence(
    paper_id: str,
    evidence_type: str | None = None,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    ctx: WorkspaceContext = Depends(get_ctx),
) -> dict[str, Any]:
    if len(paper_id) > 120 or any(ch in paper_id for ch in ("/", "\\", "..", "\x00")):
        raise HTTPException(status_code=400, detail={"code": "invalid_paper_id", "message": "invalid paper id"})
    res = svc.evidence(ctx, paper_id, evidence_type=evidence_type, limit=limit, offset=offset)
    if res is None:
        raise HTTPException(status_code=404, detail={"code": "paper_not_found", "message": f"paper {paper_id!r} not found"})
    return res


@router.get("/papers/{document_id}/document")
def paper_document(document_id: str, ctx: WorkspaceContext = Depends(get_ctx)) -> Response:
    """Controlled PDF access by document ID only (never an arbitrary path)."""
    path = svc.document_path(ctx, document_id)
    if path is None:
        raise HTTPException(status_code=404, detail={"code": "document_not_available", "message": "document not available for this controlled document id"})
    data = path.read_bytes()
    return Response(
        content=data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{document_id}.pdf"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        },
    )
