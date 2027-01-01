"""Agent-native research workspace helpers (Phase 8.4.1).

Thin, generic wrappers over existing QuantLab engines and registries:
data catalog/quality, arbitrary-expression factor evaluation, Spec V2 backtests,
experiment records (extending the existing Run Manifest), reports and quality
checks.  No task-specific business logic lives here.
"""

from __future__ import annotations

from quantlab.lab.catalog import catalog, describe_dataset, quality_report
from quantlab.lab.doctor import run_doctor
from quantlab.lab.experiment_tools import (
    compare_experiment_records,
    create_experiment,
    list_experiment_records,
    reproduce_experiment_record,
    show_experiment_record,
)
from quantlab.lab.factor_tools import (
    correlate_factors,
    evaluate_factor,
    neutralize_factor,
    validate_expression,
)
from quantlab.lab.quality_tools import audit_research, bias_check_research, validate_research
from quantlab.lab.report_tools import export_report, generate_report, inspect_report
from quantlab.lab.workspace import (
    experiment_dir,
    init_workspace,
    research_workspace_dir,
    workspace_manifest,
)

__all__ = [
    "audit_research",
    "bias_check_research",
    "catalog",
    "compare_experiment_records",
    "correlate_factors",
    "create_experiment",
    "describe_dataset",
    "evaluate_factor",
    "experiment_dir",
    "export_report",
    "generate_report",
    "init_workspace",
    "inspect_report",
    "list_experiment_records",
    "neutralize_factor",
    "quality_report",
    "reproduce_experiment_record",
    "research_workspace_dir",
    "run_doctor",
    "show_experiment_record",
    "validate_expression",
    "validate_research",
    "workspace_manifest",
]
