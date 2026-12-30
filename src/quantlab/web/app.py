"""FastAPI application factory for the QuantLab read-only web workspace."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from quantlab.config import Settings
from quantlab.paper.util import iso_ts
from quantlab.web.cache import TTLCache
from quantlab.web.config import WebConfig, query_time_payload
from quantlab.web.dependencies import resolve_mode
from quantlab.web.routers import alpha, data, forward, meta, operations, paper, papers, research
from quantlab.web.serializers.common import error_payload, sanitize_text

API_PREFIX = "/api/v1"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _error_response(request: Request, status: int, code: str, message: str, detail: Any = None) -> JSONResponse:
    mode = None
    try:
        mode, _ = resolve_mode(request)
    except Exception:  # noqa: BLE001
        mode = None
    payload = error_payload(code, message, status=status, detail=detail, mode=None)
    payload["data_mode"] = mode
    payload.update(query_time_payload())
    return JSONResponse(payload, status_code=status, headers={"X-QuantLab-Error": code})


def _install_security_headers(app: FastAPI) -> None:
    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Any:
        # Read-only by construction: refuse non-safe HTTP methods on the API surface.
        if request.url.path.startswith(API_PREFIX) and request.method.upper() not in SAFE_METHODS:
            return _error_response(request, 405, "read_only_violation", f"method {request.method} is not allowed; the web workspace API is strictly read-only")
        if request.method.upper() not in SAFE_METHODS and request.url.path not in ("/",):
            return _error_response(request, 405, "read_only_violation", f"method {request.method} is not allowed; the web workspace is strictly read-only")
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
        config = WebConfig(
            settings=Settings(
                data_dir=Path(os.environ.get("QUANTLAB_DATA_DIR", "data")),
                artifacts_dir=Path(os.environ.get("QUANTLAB_ARTIFACTS_DIR", "artifacts")),
            ),
            default_mode=os.environ.get("QUANTLAB_WEB_MODE", "FORWARD_PAPER"),
            replay_window=os.environ.get("QUANTLAB_WEB_REPLAY_WINDOW", "60d"),
            frontend_dir=Path(os.environ["QUANTLAB_WEB_FRONTEND_DIR"]) if os.environ.get("QUANTLAB_WEB_FRONTEND_DIR") else None,
        )
    app = FastAPI(
        title="QuantLab Web Workspace API",
        description=(
            "Read-only API for the QuantLab AI Quant Research Workspace. "
            "Data modes: FORWARD_PAPER (real read-only paper state), HISTORICAL_REPLAY (historical replay DB), "
            "DEMO (isolated synthetic dataset). No write endpoints, no SQL execution, no arbitrary paths."
        ),
        version="1.0.0",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
    )
    app.state.web_config = config
    app.state.cache = TTLCache(maxsize=512, default_ttl=config.cache_ttl_s)

    if config.dev_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(config.dev_origins),
            allow_credentials=False,
            allow_methods=["GET", "HEAD", "OPTIONS"],
            allow_headers=["Content-Type", "X-QuantLab-Mode", "X-QuantLab-Replay-Window"],
        )

    for r in (meta.router, paper.router, forward.router, alpha.router, research.router, papers.router, data.router, operations.router):
        app.include_router(r, prefix=API_PREFIX)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict[str, Any]:
        return {"status": "ok", "read_only": True, "time": iso_ts(), "default_mode": config.default_mode}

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
        def spa(full_path: str) -> Any:
            if full_path.startswith("api/"):
                return _error_response(request=None, status=404, code="not_found", message="API route not found")  # type: ignore[arg-type]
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
