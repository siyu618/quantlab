"""Phase 4.1 declarative generic research engine.

Layers: spec_v2 (description/schema) → expressions (safe factor AST) →
operators (unified registry) → expander (experiment matrix) → compiler
(typed plan) → executor (execution) ; lineage holds artifact lineage/cache.
"""

from quantlab.engine.spec_v2 import (
    API_VERSION,
    KIND,
    ResearchSpecV2Error,
    expand_defaults,
    load_spec_v2,
    validate_spec_v2,
)

__all__ = [
    "API_VERSION",
    "KIND",
    "ResearchSpecV2Error",
    "expand_defaults",
    "load_spec_v2",
    "validate_spec_v2",
]
