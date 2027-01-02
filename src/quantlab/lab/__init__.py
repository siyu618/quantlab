"""Agent-native research workspace helpers (Phase 8.4.1+).

Thin, generic wrappers over existing QuantLab engines and registries:
data catalog/quality, arbitrary-expression factor evaluation, Spec V2 backtests,
experiment records (extending the existing Run Manifest), reports and quality
checks.  No task-specific business logic lives here.

Exports are loaded lazily (PEP 562 ``__getattr__``) so lightweight consumers
such as the sandboxed ``quantlab.lab.custom_factor_runner`` can import
``quantlab.lab.custom_factor`` without importing the full research stack
(duckdb/reporting/web/provider modules) at package import time.
"""

from __future__ import annotations

import importlib

_EXPORTS: dict[str, tuple[str, str]] = {
    "catalog": ("quantlab.lab.catalog", "catalog"),
    "describe_dataset": ("quantlab.lab.catalog", "describe_dataset"),
    "quality_report": ("quantlab.lab.catalog", "quality_report"),
    "run_doctor": ("quantlab.lab.doctor", "run_doctor"),
    "compare_experiment_records": ("quantlab.lab.experiment_tools", "compare_experiment_records"),
    "create_experiment": ("quantlab.lab.experiment_tools", "create_experiment"),
    "list_experiment_records": ("quantlab.lab.experiment_tools", "list_experiment_records"),
    "reproduce_experiment_record": ("quantlab.lab.experiment_tools", "reproduce_experiment_record"),
    "show_experiment_record": ("quantlab.lab.experiment_tools", "show_experiment_record"),
    "correlate_factors": ("quantlab.lab.factor_tools", "correlate_factors"),
    "evaluate_factor": ("quantlab.lab.factor_tools", "evaluate_factor"),
    "neutralize_factor": ("quantlab.lab.factor_tools", "neutralize_factor"),
    "validate_expression": ("quantlab.lab.factor_tools", "validate_expression"),
    "audit_research": ("quantlab.lab.quality_tools", "audit_research"),
    "bias_check_research": ("quantlab.lab.quality_tools", "bias_check_research"),
    "validate_research": ("quantlab.lab.quality_tools", "validate_research"),
    "export_report": ("quantlab.lab.report_tools", "export_report"),
    "generate_report": ("quantlab.lab.report_tools", "generate_report"),
    "inspect_report": ("quantlab.lab.report_tools", "inspect_report"),
    "experiment_dir": ("quantlab.lab.workspace", "experiment_dir"),
    "init_workspace": ("quantlab.lab.workspace", "init_workspace"),
    "research_workspace_dir": ("quantlab.lab.workspace", "research_workspace_dir"),
    "workspace_manifest": ("quantlab.lab.workspace", "workspace_manifest"),
}

__all__ = sorted(_EXPORTS)


def __getattr__(name: str):
    if name in _EXPORTS:
        mod_name, attr = _EXPORTS[name]
        value = getattr(importlib.import_module(mod_name), attr)
        globals()[name] = value
        return value
    if not name.startswith("_"):
        try:
            module = importlib.import_module(f"quantlab.lab.{name}")
        except ModuleNotFoundError as exc:
            if exc.name != f"quantlab.lab.{name}":
                raise
        else:
            globals()[name] = module
            return module
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(__all__))
