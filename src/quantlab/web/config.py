"""Web workspace configuration, data modes and source paths."""

from __future__ import annotations

import datetime as dt
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from quantlab.config import Settings
from quantlab.paper.util import CST, iso_ts

MODES = ("FORWARD_PAPER", "HISTORICAL_REPLAY", "DEMO")
REPLAY_WINDOWS = ("60d", "250d")

MODE_LABELS = {
    "FORWARD_PAPER": {
        "label": "FORWARD_PAPER",
        "label_zh": "真实前向纸面交易",
        "description": "Read-only view of the real local forward paper environment (no broker, no real money).",
        "description_zh": "真实本地前向纸面交易环境的只读视图（无券商、无真实资金）。",
        "is_real": True,
        "is_prospective_evidence": True,
    },
    "HISTORICAL_REPLAY": {
        "label": "HISTORICAL_REPLAY",
        "label_zh": "历史回放（非前向证据）",
        "description": "Historical replay database only — simulated historical fills; NEVER forward evidence.",
        "description_zh": "仅历史回放数据库——历史模拟成交；绝不作为前向证据。",
        "is_real": False,
        "is_prospective_evidence": False,
    },
    "DEMO": {
        "label": "DEMO",
        "label_zh": "演示 / 合成数据",
        "description": "Isolated synthetic DEMO dataset — not real market data, not forward evidence, not real fills.",
        "description_zh": "隔离的合成演示数据——非真实行情、非前向证据、非真实成交。",
        "is_real": False,
        "is_prospective_evidence": False,
    },
}


@dataclass
class WebConfig:
    settings: Settings
    default_mode: str = "FORWARD_PAPER"
    replay_window: str = "60d"
    frontend_dir: Path | None = None
    cache_ttl_s: float = 15.0
    static_cache_ttl_s: float = 300.0
    dev_origins: list[str] = field(default_factory=list)
    runtime_dir: Path | None = None

    def __post_init__(self) -> None:
        if self.default_mode not in MODES:
            raise ValueError(f"invalid mode {self.default_mode!r}; expected one of {MODES}")
        if self.replay_window not in REPLAY_WINDOWS:
            raise ValueError(f"invalid replay window {self.replay_window!r}; expected one of {REPLAY_WINDOWS}")
        if self.frontend_dir is None:
            candidates = [
                Path(__file__).resolve().parents[3] / "web" / "dist",
                Path.cwd() / "web" / "dist",
            ]
            self.frontend_dir = next((p for p in candidates if p.exists()), candidates[0])
        self.frontend_dir = Path(self.frontend_dir)


@dataclass
class ModeContext:
    mode: str
    replay_window: str
    config: WebConfig
    settings: Settings = field(init=False)
    artifacts_dir: Path = field(init=False)
    data_dir: Path = field(init=False)

    def __post_init__(self) -> None:
        self.settings = self.config.settings
        self.artifacts_dir = Path(self.settings.artifacts_dir)
        self.data_dir = Path(self.settings.data_dir)

    # ----- paths (production artifacts are never written)
    @property
    def paper_db(self) -> Path:
        if self.mode == "HISTORICAL_REPLAY":
            return self.artifacts_dir / "paper" / "replay" / f"phase7_{self.replay_window}" / "paper.sqlite"
        return self.artifacts_dir / "paper" / "paper.sqlite"

    @property
    def forward_db(self) -> Path:
        return self.artifacts_dir / "forward" / "forward.sqlite"

    @property
    def replay_dir(self) -> Path:
        return self.artifacts_dir / "paper" / "replay" / f"phase7_{self.replay_window}"

    @property
    def replay_summary_path(self) -> Path:
        return self.replay_dir / "replay_summary.json"

    @property
    def meta_db(self) -> Path:
        return self.data_dir / "meta.sqlite"

    @property
    def standardized_dir(self) -> Path:
        return self.data_dir / "standardized"

    @property
    def mode_info(self) -> dict[str, Any]:
        info = dict(MODE_LABELS[self.mode])
        info.update({"mode": self.mode, "replay_window": self.replay_window if self.mode == "HISTORICAL_REPLAY" else None})
        return info

    def fingerprint(self) -> str:
        """Cache fingerprint covering mode, window, DB/artifacts and data version."""
        from quantlab.web.cache import file_signature

        if self.mode == "DEMO":
            return "demo-v1"
        paths = [
            self.meta_db,
            self.paper_db,
            self.forward_db,
            self.artifacts_dir / "research" / "phase3_5" / "factor_metrics.parquet",
            self.artifacts_dir / "research" / "phase3_5" / "factor_screening.json",
            self.artifacts_dir / "research" / "phase6" / "phase6.sqlite",
            self.artifacts_dir / "research" / "phase4" / "research.sqlite",
            self.artifacts_dir / "research" / "phase4_1" / "engine.sqlite",
            self.artifacts_dir / "papers" / "registry.sqlite",
            self.artifacts_dir / "papers" / "knowledge.sqlite",
            self.artifacts_dir / "logs" / "operations.jsonl",
        ]
        sig = file_signature(paths)
        return f"{self.mode}:{self.replay_window}:{sig}"


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.UTC)


def query_time_payload() -> dict[str, str]:
    now = now_utc()
    return {
        "query_time": iso_ts(now),
        "query_time_cst": now.astimezone(CST).isoformat(),
        "market_timezone": "Asia/Shanghai",
    }


def clean_number(value: Any) -> float | None:
    """Convert DB numeric values to JSON-safe float; null/NaN/inf -> None (never 0)."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return f


def parse_json_obj(value: Any) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if not value:
        return {}
    try:
        parsed = json.loads(value)
        return parsed if isinstance(parsed, dict) else {}
    except (TypeError, ValueError):
        return {}
