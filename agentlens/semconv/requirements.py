"""按操作名查「法规」：每条操作的 Required / Recommended / 建议 span 名 / 建议 Kind。

规范里的 Requirement Level 是分三档的：
  Required    —— 缺了就叫"不合规"
  Recommended —— 缺了只是"建议补全"
  Opt-In      —— 默认不采集（内容型属性），不算缺失

把三档拆开是关键：如果把 Recommended 也当 Required，几乎所有埋点都会被判失败，
评分就失去信噪比；反过来只查 Required，又看不出「用起来方不方便」。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from .attributes import A, OPERATIONS

# 每项操作：(required, recommended, 建议 span 名模板, 建议 kind)
# 模板里的 {x} 用 _label() 解析，只用于展示。
_RULES: Dict[str, Tuple[Tuple[str, ...], Tuple[str, ...], str, str]] = {
    "invoke_agent": (
        (A.OPERATION_NAME, A.AGENT_NAME),
        (A.AGENT_ID, A.CONVERSATION_ID, A.AGENT_VERSION),
        "invoke_agent {gen_ai.agent.name}", "internal",
    ),
    "create_agent": (
        (A.OPERATION_NAME, A.AGENT_NAME),
        (A.AGENT_ID, A.PROVIDER_NAME),
        "create_agent {gen_ai.agent.name}", "client",
    ),
    "invoke_workflow": (
        (A.OPERATION_NAME,),
        (A.WORKFLOW_NAME,),
        "invoke_workflow {gen_ai.workflow.name}", "internal",
    ),
    "chat": (
        (A.OPERATION_NAME, A.PROVIDER_NAME, A.REQUEST_MODEL),
        (A.RESPONSE_MODEL, A.USAGE_INPUT_TOKENS, A.USAGE_OUTPUT_TOKENS,
         A.RESPONSE_FINISH_REASONS, A.RESPONSE_ID, A.CONVERSATION_ID),
        "{gen_ai.operation.name} {gen_ai.request.model}", "client",
    ),
    "text_completion": (
        (A.OPERATION_NAME, A.PROVIDER_NAME, A.REQUEST_MODEL),
        (A.RESPONSE_MODEL, A.USAGE_INPUT_TOKENS, A.USAGE_OUTPUT_TOKENS),
        "text_completion {gen_ai.request.model}", "client",
    ),
    "generate_content": (
        (A.OPERATION_NAME, A.PROVIDER_NAME, A.REQUEST_MODEL),
        (A.RESPONSE_MODEL, A.USAGE_INPUT_TOKENS, A.USAGE_OUTPUT_TOKENS),
        "generate_content {gen_ai.request.model}", "client",
    ),
    "embeddings": (
        (A.OPERATION_NAME, A.PROVIDER_NAME, A.REQUEST_MODEL),
        (A.USAGE_INPUT_TOKENS,),
        "embeddings {gen_ai.request.model}", "client",
    ),
    "retrieval": (
        (A.OPERATION_NAME,),
        (A.DATA_SOURCE_ID,),
        "retrieval {gen_ai.data_source.id}", "internal",
    ),
    "execute_tool": (
        (A.OPERATION_NAME, A.TOOL_NAME),
        (A.TOOL_CALL_ID, A.TOOL_TYPE),
        "execute_tool {gen_ai.tool.name}", "internal",
    ),
    "plan": (
        (A.OPERATION_NAME,),
        (A.AGENT_NAME,),
        "plan {gen_ai.agent.name}", "internal",
    ),
}

_DEFAULT_RULE: Tuple[Tuple[str, ...], Tuple[str, ...], str, str] = (
    (A.OPERATION_NAME,), (), "{gen_ai.operation.name}", "internal")


@dataclass(frozen=True)
class Requirement:
    """某条操作的完整要求包。`operation` 为空串表示"未知操作"的兜底条目。"""

    operation: str
    required: Tuple[str, ...] = ()
    recommended: Tuple[str, ...] = ()
    span_name_hint: str = ""
    suggested_kind: str = "internal"

    def missing_required(self, attributes: Dict[str, object]) -> List[str]:
        return [k for k in self.required if _empty(attributes.get(k))]

    def missing_recommended(self, attributes: Dict[str, object]) -> List[str]:
        return [k for k in self.recommended if _empty(attributes.get(k))]


def _empty(value: object) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, (list, tuple, dict)):
        return len(value) == 0
    return False


def requirements_for(operation: Optional[str]) -> Requirement:
    """按操作名取要求；未知操作返回兜底（只要求 gen_ai.operation.name）。"""
    op = (operation or "").strip().lower()
    if op not in _RULES:
        return Requirement("", *_DEFAULT_RULE)
    req, rec, hint, kind = _RULES[op]
    return Requirement(op, req, rec, hint, kind)


def known_operations() -> Tuple[str, ...]:
    return tuple(sorted(OPERATIONS))
