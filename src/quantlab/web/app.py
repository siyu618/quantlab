"""FastAPI application factory for the QuantLab read-only web workspace."""

from __future__ import annotations

import html
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from quantlab.config import Settings
from quantlab.paper.util import iso_ts
from quantlab.web.cache import TTLCache
from quantlab.web.config import WebConfig, query_time_payload
from quantlab.web.dependencies import resolve_mode
from quantlab.web.routers import (
    alpha,
    assistant,
    data,
    forward,
    meta,
    operations,
    paper,
    papers,
    research,
)
from quantlab.web.serializers.common import error_payload, sanitize_text

API_PREFIX = "/api/v1"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
EXEC_PREFIXES = ("/api/v1/assistant", "/api/v1/jobs", "/api/v1/notifications", "/api/v1/auth")


def _is_exec_path(path: str) -> bool:
    return any(path == p or path.startswith(p + "/") for p in EXEC_PREFIXES)


def _error_response(request: Request, status: int, code: str, message: str, detail: Any = None) -> JSONResponse:
    mode = None
    window = None
    try:
        mode, window = resolve_mode(request)
    except Exception:  # noqa: BLE001
        mode = None
    payload = error_payload(code, message, status=status, detail=detail, mode=None)
    payload["data_mode"] = mode
    if mode == "HISTORICAL_REPLAY":
        payload["replay_window"] = window
    payload.update(query_time_payload())
    return JSONResponse(payload, status_code=status, headers={"X-QuantLab-Error": code})


def _render_local_docs(openapi: dict[str, Any]) -> str:
    """Self-contained local API index (no external CDN scripts/fonts; CSP-safe)."""
    info = openapi.get("info") or {}
    paths = openapi.get("paths") or {}
    rows: list[str] = []
    for path in sorted(paths):
        for method, op in sorted((paths[path] or {}).items()):
            if method.lower() not in ("get", "head", "options"):
                continue
            summary = html.escape(str((op or {}).get("summary") or ""))
            desc = html.escape(str((op or {}).get("description") or ""))
            params = ", ".join(html.escape(str(p.get("name"))) for p in ((op or {}).get("parameters") or []) if isinstance(p, dict))
            rows.append(
                f"<tr><td class='m'>{html.escape(method.upper())}</td><td class='p'><code>{html.escape(path)}</code></td>"
                f"<td>{summary}</td><td class='d'>{desc}</td><td class='params'>{params}</td></tr>"
            )
    return (
        "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width, initial-scale=1'>"
        f"<title>{html.escape(str(info.get('title') or 'QuantLab API'))} — API reference</title>"
        "<style>body{font-family:Inter,system-ui,-apple-system,'PingFang SC',sans-serif;margin:0;background:#f6f8fb;color:#0f172a}"
        "main{max-width:1200px;margin:0 auto;padding:28px 20px}h1{font-size:22px;margin:0 0 6px}p{color:#475569;font-size:13px;line-height:1.55}"
        "table{border-collapse:collapse;width:100%;background:#fff;border:1px solid #e2e8f0;font-size:12.5px;margin-top:16px}"
        "th,td{padding:6px 9px;border-bottom:1px solid #e2e8f0;text-align:left;vertical-align:top}th{background:#f1f5f9;color:#475569;font-weight:600}"
        "code{font-family:ui-monospace,SFMono-Regular,Menlo,monospace;font-size:12px}.m{font-family:ui-monospace,monospace;color:#15803d;font-weight:600}"
        ".d{color:#64748b;max-width:360px}.params{color:#64748b;max-width:220px}a{color:#2563eb}"
        "nav{display:flex;gap:12px;flex-wrap:wrap;margin-top:10px}</style></head><body><main>"
        f"<h1>{html.escape(str(info.get('title') or 'QuantLab Web Workspace API'))}</h1>"
        f"<p>{html.escape(str(info.get('description') or ''))}</p>"
        "<p>Read-only API: only GET/HEAD/OPTIONS are allowed. This page is generated locally from the OpenAPI document "
        "(no external CDN scripts or fonts). Machine-readable schema: <a href='/api/openapi.json'>/api/openapi.json</a>.</p>"
        f"<nav><a href='/api/openapi.json'>OpenAPI JSON</a><span>·</span><span>{len(paths)} paths</span></nav>"
        "<table><thead><tr><th>Method</th><th>Path</th><th>Summary</th><th>Description</th><th>Parameters</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></main></body></html>"
    )


def _install_security_headers(app: FastAPI) -> None:
    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Any:
        path = request.url.path
        if _is_exec_path(path):
            # Separate authenticated execution layer (Phase 8.3): Host/body-size checks here,
            # auth + CSRF + Origin are enforced by router dependencies.
            svc = getattr(request.app.state, "assistant", None)
            if svc is not None:
                svc.ensure_initialized()
                if not svc.security.check_host(request.headers.get("host")):
                    return _error_response(request, 403, "host_not_allowed", "Host header is not in the local allow-list")
                cl = request.headers.get("content-length")
                if request.method.upper() not in SAFE_METHODS and cl:
                    try:
                        if int(cl) > svc.security.max_body_bytes:
                            return _error_response(request, 413, "request_too_large", "request body exceeds size limit")
                    except ValueError:
                        return _error_response(request, 400, "invalid_content_length", "invalid Content-Length")
        elif request.method.upper() not in SAFE_METHODS:
            # Existing workspace API remains strictly read-only.
            return _error_response(request, 405, "read_only_violation", f"method {request.method} is not allowed; the web workspace API is strictly read-only")
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        ctype = response.headers.get("content-type", "")
        if ctype.startswith("text/html"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; font-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'",
            )
        response.headers.setdefault("Cache-Control", "no-store" if request.url.path.startswith(API_PREFIX) else "no-cache")
        return response


def create_app(config: WebConfig | None = None) -> FastAPI:
    if config is None:
        config = _env_config()
    app = FastAPI(
        title="QuantLab Web Workspace API",
        description=(
            "Read-only API for the QuantLab AI Quant Research Workspace. "
            "Data modes: FORWARD_PAPER (real read-only paper state), HISTORICAL_REPLAY (historical replay DB), "
            "DEMO (isolated synthetic dataset). No write endpoints, no SQL execution, no arbitrary paths."
        ),
        version="1.0.0",
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    app.state.web_config = config
    app.state.cache = TTLCache(maxsize=512, default_ttl=config.cache_ttl_s)
    from quantlab.assistant.service import AssistantService

    assistant_service = AssistantService(config)
    app.state.assistant = assistant_service
    app.state.assistant_started = False

    async def _start_assistant() -> None:
        # Candidate smoke-test starts (deploy) skip assistant recovery/embedded worker so
        # they never touch production assistant state; normal service starts it.
        if os.environ.get("QUANTLAB_SKIP_ASSISTANT_START") == "1":
            return
        assistant_service.start()
        app.state.assistant_started = True

    app.router.on_startup.append(_start_assistant)
    app.router.on_shutdown.append(assistant_service.shutdown)

    if config.dev_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(config.dev_origins),
            allow_credentials=False,
            allow_methods=["GET", "HEAD", "OPTIONS"],
            allow_headers=["Content-Type", "X-QuantLab-Mode", "X-QuantLab-Replay-Window"],
        )

    for r in (meta.router, paper.router, forward.router, alpha.router, research.router, papers.router, data.router, operations.router, assistant.router):
        app.include_router(r, prefix=API_PREFIX)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, Any]:
        return {"status": "ok", "read_only": True, "time": iso_ts(), "default_mode": config.default_mode}

    @app.get("/api/docs", include_in_schema=False)
    def api_docs() -> HTMLResponse:
        return HTMLResponse(_render_local_docs(app.openapi()))

    @app.get("/api/redoc", include_in_schema=False)
    def api_redoc() -> RedirectResponse:
        return RedirectResponse(url="/api/docs", status_code=307)

    @app.exception_handler(StarletteHTTPException)
    async def http_exc_handler(request: Request, exc: StarletteHTTPException) -> JSONResponse:
        detail = exc.detail
        code = {404: "not_found", 405: "method_not_allowed", 400: "bad_request", 422: "validation_error"}.get(exc.status_code, "http_error")
        message = str(detail) if not isinstance(detail, dict) else str(detail.get("message") or detail)
        if isinstance(detail, dict):
            code = str(detail.get("code") or code)
            extra = {k: v for k, v in detail.items() if k not in ("code", "message")}
        else:
            extra = None
        return _error_response(request, exc.status_code, code, message, detail=extra)

    @app.exception_handler(RequestValidationError)
    async def validation_exc_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        errors = [{"loc": list(e.get("loc", [])), "msg": sanitize_text(e.get("msg"), max_len=200), "type": e.get("type")} for e in exc.errors()[:20]]
        return _error_response(request, 422, "validation_error", "request validation failed", detail=errors)

    @app.exception_handler(ValueError)
    async def value_exc_handler(request: Request, exc: ValueError) -> JSONResponse:
        return _error_response(request, 400, "invalid_request", str(exc) or "invalid request")

    @app.exception_handler(LookupError)
    async def lookup_exc_handler(request: Request, exc: LookupError) -> JSONResponse:
        return _error_response(request, 404, "not_found", str(exc) or "not found")

    @app.exception_handler(Exception)
    async def generic_exc_handler(request: Request, exc: Exception) -> JSONResponse:
        return _error_response(request, 500, "internal_error", f"internal error ({type(exc).__name__})")

    _install_security_headers(app)

    frontend = Path(config.frontend_dir) if config.frontend_dir else None
    if frontend is not None and frontend.exists() and (frontend / "index.html").exists():
        assets = frontend / "assets"
        if assets.exists():
            app.mount("/assets", StaticFiles(directory=str(assets)), name="assets")
        if (frontend / "favicon.svg").exists():
            @app.get("/favicon.svg", include_in_schema=False)
            def favicon() -> FileResponse:
                return FileResponse(str(frontend / "favicon.svg"), media_type="image/svg+xml")

        @app.get("/{full_path:path}", include_in_schema=False)
        def spa(request: Request, full_path: str) -> Any:
            if full_path.startswith("api/"):
                return _error_response(request, 404, "not_found", "API route not found")
            base = frontend.resolve()
            candidate = (frontend / full_path).resolve()
            try:
                candidate.relative_to(base)
            except ValueError:
                return HTMLResponse("Not found", status_code=404)
            if full_path and candidate.exists() and candidate.is_file():
                return FileResponse(str(candidate))
            return FileResponse(str(frontend / "index.html"), media_type="text/html")
    else:
        @app.get("/", include_in_schema=False)
        def root_placeholder() -> HTMLResponse:
            return HTMLResponse(
                "<!doctype html><html><head><meta charset='utf-8'><title>QuantLab Web Workspace</title></head>"
                "<body style='font-family:system-ui;padding:2rem;max-width:720px;margin:auto'>"
                "<h1>QuantLab Web Workspace — frontend not built</h1>"
                "<p>The API is running at <code>/api/v1</code> (<a href='/api/docs'>OpenAPI docs</a>).</p>"
                "<p>Build the frontend: <code>cd web &amp;&amp; npm ci &amp;&amp; npm run build</code>, then restart "
                "<code>quantlab web</code>. For development: <code>npm run dev</code> (Vite proxy to 127.0.0.1:8787).</p>"
                "</body></html>"
            )

    return app


def _env_config() -> WebConfig:
    from quantlab.web.config import WebConfig as WC

    origins = [x for x in os.environ.get("QUANTLAB_WEB_DEV_ORIGINS", "").split(",") if x.strip()]
    return WC(
        settings=Settings(
            data_dir=Path(os.environ.get("QUANTLAB_DATA_DIR", "data")),
            artifacts_dir=Path(os.environ.get("QUANTLAB_ARTIFACTS_DIR", "artifacts")),
        ),
        default_mode=os.environ.get("QUANTLAB_WEB_MODE", "FORWARD_PAPER"),
        replay_window=os.environ.get("QUANTLAB_WEB_REPLAY_WINDOW", "60d"),
        frontend_dir=Path(os.environ["QUANTLAB_WEB_FRONTEND_DIR"]) if os.environ.get("QUANTLAB_WEB_FRONTEND_DIR") else None,
        dev_origins=origins,  # type: ignore[call-arg]
    )


app = create_app() if os.environ.get("QUANTLAB_WEB_AUTO_APP") == "1" else None
