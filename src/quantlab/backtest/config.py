"""Backtest configuration and deterministic hashing."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from dataclasses import asdict, dataclass, replace
from typing import Any

from quantlab.timeutil import parse_date, to_iso


@dataclass(frozen=True)
class BacktestConfig:
    symbol: str = "510300"
    asset_type: str = "etf"  # "etf" | "stock" | "index"
    start_date: dt.date = dt.date(2024, 1, 1)
    end_date: dt.date = dt.date(2024, 12, 31)
    strategy: str = "ma_timing"
    ma_window: int = 20
    initial_capital: float = 1_000_000.0
    commission_rate: float = 0.0003
    min_commission: float = 5.0
    stamp_duty_rate: float = 0.0
    slippage_bps: float = 2.0
    lot_size: int = 100
    invest_fraction: float = 1.0
    dividend_tax_rate: float = 0.0
    risk_free_rate: float = 0.0
    warmup_calendar_days: int = 90

    def __post_init__(self) -> None:
        if self.asset_type not in ("etf", "stock", "index"):
            raise ValueError(f"asset_type must be etf|stock|index, got {self.asset_type!r}")
        if self.strategy not in ("ma_timing",):
            raise ValueError(f"unsupported strategy {self.strategy!r}; available: ma_timing")
        if self.ma_window < 1:
            raise ValueError("ma_window must be >= 1")
        if self.initial_capital <= 0:
            raise ValueError("initial_capital must be > 0")
        if self.lot_size < 1:
            raise ValueError("lot_size must be >= 1")
        if not (0 < self.invest_fraction <= 1):
            raise ValueError("invest_fraction must be in (0, 1]")
        for name in (
            "commission_rate",
            "min_commission",
            "stamp_duty_rate",
            "slippage_bps",
            "dividend_tax_rate",
            "risk_free_rate",
        ):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be >= 0")
        if isinstance(self.start_date, str):
            object.__setattr__(self, "start_date", parse_date(self.start_date))
        if isinstance(self.end_date, str):
            object.__setattr__(self, "end_date", parse_date(self.end_date))
        if self.start_date > self.end_date:
            raise ValueError("start_date must be <= end_date")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["start_date"] = to_iso(self.start_date)[:10]
        d["end_date"] = to_iso(self.end_date)[:10]
        return d

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> BacktestConfig:
        data = dict(data)
        for key in ("start_date", "end_date"):
            if key in data and isinstance(data[key], str):
                data[key] = parse_date(data[key])
        return cls(**data)

    @classmethod
    def from_kwargs(cls, **kwargs: Any) -> BacktestConfig:
        return cls(**kwargs)

    def with_updates(self, **kwargs: Any) -> BacktestConfig:
        return replace(self, **kwargs)

    def config_hash(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]
