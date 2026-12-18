"""语义约定层：常量 / 要求的载荷 / 符合性评分。"""

from .attributes import (
    A, OPERATIONS, SPAN_KINDS, PROVIDERS, METRIC_NAMES,
    span_name_for, is_agent_operation, is_model_operation,
    operation_of, requires_genai_kind,
)
from .requirements import Requirement, requirements_for, known_operations
from .conformance import Grade, Finding, grade_span, grade_spans, summarize

__all__ = [
    "A", "OPERATIONS", "SPAN_KINDS", "PROVIDERS", "METRIC_NAMES",
    "span_name_for", "is_agent_operation", "is_model_operation",
    "operation_of", "requires_genai_kind", "Requirement", "requirements_for",
    "known_operations", "Grade", "Finding", "grade_span", "grade_spans",
    "summarize",
]
