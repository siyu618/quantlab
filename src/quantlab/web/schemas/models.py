"""Pydantic v2 response models (OpenAPI documentation + validation).

Models allow extra fields where domain payloads are intentionally rich; core
contract fields are typed.  Every response carries the data-mode envelope.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


class Envelope(BaseModel):
    model_config = ConfigDict(extra="allow")
    data_mode: Literal["FORWARD_PAPER", "HISTORICAL_REPLAY", "DEMO"]
    data_mode_label: str | None = None
    replay_window: str | None = None
    data_version: str | None = None
    latest_trading_day: str | None = None
    as_of: str | None = None
    source: str | None = None
    query_time: str | None = None
    query_time_cst: str | None = None
    market_timezone: str | None = "Asia/Shanghai"
    read_only: bool = True
    synthetic_demo: bool | None = None
    demo_label: str | None = None


class PageInfo(BaseModel):
    model_config = ConfigDict(extra="allow")
    limit: int
    offset: int
    total: int
    has_more: bool
    page: int


class ErrorBody(BaseModel):
    code: str
    message: str
    detail: Any = None
    status: int


class ErrorEnvelope(BaseModel):
    error: ErrorBody
    status: int
    data_mode: str | None = None


class ModeInfo(BaseModel):
    mode: str
    label: str
    label_zh: str
    description: str
    description_zh: str
    is_real: bool
    is_prospective_evidence: bool
    replay_window: str | None = None


class MetaContextResponse(Envelope):
    default_mode: str
    modes: list[ModeInfo]
    replay_windows: list[str]
    calendar_today_cst: str | None = None
    data_updated_at: str | None = None
    latest_index_date: str | None = None
    artifact_version: str | None = None
    system_state: str | None = None
    system_state_sections: dict[str, Any] | None = None
    server_version: str | None = None
    read_only_enforced: bool = True


class KpiBlock(BaseModel):
    model_config = ConfigDict(extra="allow")
    total_assets_cny: float | None = None
    initial_capital_cny: float | None = None
    today_pnl_cny: float | None = None
    cumulative_return: float | None = None
    relative_csi500_return: float | None = None
    current_max_drawdown: float | None = None
    active_strategy_count: int | None = None


class OverviewResponse(Envelope):
    available: bool = True
    range: str | None = None
    dates: list[str] = Field(default_factory=list)
    kpis: dict[str, Any] | None = None
    series: dict[str, Any] | None = None
    ranking: list[dict[str, Any]] = Field(default_factory=list)
    comparison: list[dict[str, Any]] = Field(default_factory=list)
    recent_tasks: list[dict[str, Any]] = Field(default_factory=list)
    research_findings: list[dict[str, Any]] = Field(default_factory=list)
    data_issues: list[dict[str, Any]] = Field(default_factory=list)
    risk_alerts: list[dict[str, Any]] = Field(default_factory=list)
    reason: str | None = None


class PagedResponse(Envelope):
    available: bool = True
    items: list[dict[str, Any]] = Field(default_factory=list)
    n_items: int = 0
    total: int = 0
    page: PageInfo | None = None
    filters: dict[str, Any] | None = None
    sort: str | None = None
    facets: dict[str, Any] | None = None
    summary: dict[str, Any] | None = None
    reason: str | None = None


class AccountDetailResponse(Envelope):
    available: bool = True
    account: dict[str, Any] | None = None


class OrderDetailResponse(Envelope):
    available: bool = True
    order: dict[str, Any] | None = None
    events: list[dict[str, Any]] = Field(default_factory=list)
    trades: list[dict[str, Any]] = Field(default_factory=list)
    signal: dict[str, Any] | None = None
    timeline: list[dict[str, Any]] = Field(default_factory=list)


class ForwardSummaryResponse(Envelope):
    available: bool = True
    metrics: dict[str, Any] = Field(default_factory=dict)
    strategies: list[dict[str, Any]] = Field(default_factory=list)
    separation: dict[str, Any] | None = None
    evaluation_policy: dict[str, Any] | None = None


class ForwardObservationDetailResponse(Envelope):
    available: bool = True
    observation: dict[str, Any] | None = None


class ForwardPerformanceResponse(Envelope):
    available: bool = True
    series: dict[str, Any] = Field(default_factory=dict)
    cross_section: dict[str, Any] | None = None
    n_valid_realized_returns: int | None = None


class FactorDetailResponse(Envelope):
    available: bool = True
    factor: dict[str, Any] | None = None
    sections: dict[str, Any] | None = None


class FactorCompareResponse(Envelope):
    available: bool = True
    ids: list[str] = Field(default_factory=list)
    factors: list[dict[str, Any]] = Field(default_factory=list)
    correlation: dict[str, Any] | None = None
    pairwise: list[dict[str, Any]] = Field(default_factory=list)
    factor_return_correlation: dict[str, Any] | None = None
    top_n_overlap: dict[str, Any] | None = None
    signal_similarity: dict[str, Any] | None = None
    ic_yearly_overlay: list[dict[str, Any]] = Field(default_factory=list)


class ResearchSummaryResponse(Envelope):
    available: bool = True
    kpis: dict[str, Any] = Field(default_factory=dict)
    hypothesis_status_counts: dict[str, int] = Field(default_factory=dict)
    refuted_hypotheses: list[dict[str, Any]] = Field(default_factory=list)


class ExperimentCompareResponse(Envelope):
    available: bool = True
    ids: list[str] = Field(default_factory=list)
    runs: list[dict[str, Any]] = Field(default_factory=list)
    comparable: bool = True
    warnings: list[str] = Field(default_factory=list)
    parameter_diff: list[dict[str, Any]] = Field(default_factory=list)
    parameter_all: list[dict[str, Any]] = Field(default_factory=list)
    metric_diff: list[dict[str, Any]] = Field(default_factory=list)
    window_diff: dict[str, Any] | None = None
    definition_diff: dict[str, Any] | None = None
    artifacts: dict[str, Any] | None = None
    nav: dict[str, Any] | None = None


class PaperDetailResponse(Envelope):
    available: bool = True
    paper: dict[str, Any] | None = None
    sections: dict[str, Any] | None = None
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    comparisons: list[dict[str, Any]] = Field(default_factory=list)
    formulas: list[dict[str, Any]] = Field(default_factory=list)


class DatasetOverviewResponse(Envelope):
    available: bool = True
    kpis: dict[str, Any] = Field(default_factory=dict)
    readiness: dict[str, Any] | None = None
    recent_runs: list[dict[str, Any]] = Field(default_factory=list)
    datasets_preview: list[dict[str, Any]] = Field(default_factory=list)


class OperationsOverviewResponse(Envelope):
    available: bool = True
    health: dict[str, Any] | None = None
    daily_runs: dict[str, Any] | None = None
    scheduler: dict[str, Any] | None = None
    backups: dict[str, Any] | None = None
    parity: dict[str, Any] | None = None
    recent_logs: list[dict[str, Any]] = Field(default_factory=list)
    recent_errors: int | None = None


class SearchResponse(Envelope):
    available: bool = True
    query: str | None = None
    total: int = 0
    groups: list[dict[str, Any]] = Field(default_factory=list)


class HealthResponse(Envelope):
    available: bool = True
    overall_state: str | None = None
    sections: dict[str, Any] = Field(default_factory=dict)
    section_states: dict[str, Any] = Field(default_factory=dict)
    run_state: dict[str, Any] | None = None
    metrics: dict[str, Any] = Field(default_factory=dict)
    health_areas: dict[str, Any] | None = None


class SchedulerResponse(Envelope):
    available: bool = True
    configured: dict[str, Any] | None = None
    installed: bool | None = None
    installed_state: str | None = None
    last_run: dict[str, Any] | None = None
    recent_runs: list[dict[str, Any]] = Field(default_factory=list)
    next_plan: dict[str, Any] | None = None
    heartbeat: dict[str, Any] | None = None
    lock: dict[str, Any] | None = None
    consecutive_failures: int | None = None


class BackupsResponse(Envelope):
    available: bool = True
    n_backups: int = 0
    items: list[dict[str, Any]] = Field(default_factory=list)
    latest: dict[str, Any] | None = None


class ParityResponse(Envelope):
    available: bool = True
    overall_status: str | None = None
    all_passed: bool | None = None
    levels: list[dict[str, Any]] = Field(default_factory=list)
    regressions: dict[str, Any] = Field(default_factory=dict)
    engines: dict[str, Any] | None = None
