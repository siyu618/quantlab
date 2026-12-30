"""FastAPI dependencies: per-request workspace context and mode resolution."""

from __future__ import annotations

from fastapi import Request

from quantlab.web.config import MODES, REPLAY_WINDOWS, ModeContext, WebConfig
from quantlab.web.services.context import WorkspaceContext


def resolve_mode(request: Request) -> tuple[str, str]:
    cfg: WebConfig = request.app.state.web_config
    mode = request.headers.get("X-QuantLab-Mode") or request.query_params.get("mode") or cfg.default_mode
    mode = str(mode).strip().upper()
    if mode not in MODES:
        raise ValueError(f"invalid data mode {mode!r}; expected one of {MODES}")
    window = request.headers.get("X-QuantLab-Replay-Window") or request.headers.get("X-Replay-Window") or request.query_params.get("replay_window") or cfg.replay_window
    window = str(window).strip().lower()
    if window not in REPLAY_WINDOWS:
        raise ValueError(f"invalid replay window {window!r}; expected one of {REPLAY_WINDOWS}")
    return mode, window


def get_ctx(request: Request) -> WorkspaceContext:
    cfg: WebConfig = request.app.state.web_config
    mode, window = resolve_mode(request)
    return WorkspaceContext(ModeContext(mode=mode, replay_window=window, config=cfg), request.app.state.cache)


__all__ = ["get_ctx", "resolve_mode"]
