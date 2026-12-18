"""OpenTelemetry GenAI 语义约定的键名。

约定仓库：open-telemetry/semantic-conventions-genai（2026-06 从主仓迁出，v0.1.0 于 2026-11-21 发布）。
本文件只记录**被工具链真正用到**的那部分键，而不是整张注册表：
用不到的键抄进来只会跟着规范一起过时。
"""
from __future__ import annotations

from typing import Dict, FrozenSet, Optional


class A:
    """gen_ai.* 属性键的中央定义（集中一处，改规范只改这里）。"""

    # 操作
    OPERATION_NAME = "gen_ai.operation.name"
    # 身份
    PROVIDER_NAME = "gen_ai.provider.name"
    AGENT_NAME = "gen_ai.agent.name"
    AGENT_ID = "gen_ai.agent.id"
    AGENT_VERSION = "gen_ai.agent.version"
    AGENT_DESCRIPTION = "gen_ai.agent.description"
    CONVERSATION_ID = "gen_ai.conversation.id"
    # 模型
    REQUEST_MODEL = "gen_ai.request.model"
    RESPONSE_MODEL = "gen_ai.response.model"
    RESPONSE_ID = "gen_ai.response.id"
    RESPONSE_FINISH_REASONS = "gen_ai.response.finish_reasons"
    SYSTEM_INSTRUCTIONS = "gen_ai.system_instructions"
    INPUT_MESSAGES = "gen_ai.input.messages"
    OUTPUT_MESSAGES = "gen_ai.output.messages"
    # 用量
    USAGE_INPUT_TOKENS = "gen_ai.usage.input_tokens"
    USAGE_OUTPUT_TOKENS = "gen_ai.usage.output_tokens"
    USAGE_CACHE_READ = "gen_ai.usage.cache_read.input_tokens"
    USAGE_CACHE_WRITE = "gen_ai.usage.cache_creation.input_tokens"
    USAGE_CACHE_WRITE_V01 = "gen_ai.usage.cache_write.input_tokens"
    USAGE_REASONING = "gen_ai.usage.reasoning.output_tokens"
    # 工具
    TOOL_NAME = "gen_ai.tool.name"
    TOOL_CALL_ID = "gen_ai.tool.call.id"
    TOOL_TYPE = "gen_ai.tool.type"
    TOOL_DESCRIPTION = "gen_ai.tool.description"
    TOOL_CALL_ARGUMENTS = "gen_ai.tool.call.arguments"
    TOOL_CALL_RESULT = "gen_ai.tool.call.result"
    # 技能装载
    SKILL_ID = "gen_ai.skill.id"
    SKILL_NAME = "gen_ai.skill.name"
    SKILL_VERSION = "gen_ai.skill.version"
    # 工作流
    WORKFLOW_NAME = "gen_ai.workflow.name"
    # 请求参数
    REQUEST_TEMPERATURE = "gen_ai.request.temperature"
    REQUEST_MAX_TOKENS = "gen_ai.request.max_tokens"
    REQUEST_TOP_P = "gen_ai.request.top_p"
    # 数据源 / 检索
    DATA_SOURCE_ID = "gen_ai.data_source.id"
    # 评估
    EVAL_NAME = "gen_ai.evaluation.name"
    EVAL_SCORE_VALUE = "gen_ai.evaluation.score.value"
    EVAL_SCORE_LABEL = "gen_ai.evaluation.score.label"
    EVAL_EXPLANATION = "gen_ai.evaluation.explanation"
    # 通用
    ERROR_TYPE = "error.type"
    SERVER_ADDRESS = "server.address"
    SERVER_PORT = "server.port"

    # MCP
    MCP_METHOD_NAME = "mcp.method.name"
    MCP_SESSION_ID = "mcp.session.id"
    MCP_PROTOCOL_VERSION = "mcp.protocol.version"
    MCP_RESOURCE_URI = "mcp.resource.uri"
    JSONRPC_REQUEST_ID = "jsonrpc.request.id"

    # 本工具的扩展命名空间：不占用 gen_ai.*，避免与未来规范撞名
    LENS_ROOT_MARKER = "lens.trace.invocation.root"


OPERATIONS: FrozenSet[str] = frozenset({
    "invoke_agent", "create_agent", "invoke_workflow",
    "chat", "text_completion", "generate_content", "embeddings", "retrieval",
    "execute_tool", "plan",
})

AGENT_OPERATIONS: FrozenSet[str] = frozenset({"invoke_agent", "create_agent"})
MODEL_OPERATIONS: FrozenSet[str] = frozenset({
    "chat", "text_completion", "generate_content", "embeddings", "retrieval"})

SPAN_KINDS: FrozenSet[str] = frozenset({
    "unspecified", "internal", "server", "client", "producer", "consumer"})

# 已知的 provider 取值（gen_ai.provider.name）。非穷举：未知值合法，
# 只是在成本表里查不到单价。
PROVIDERS: FrozenSet[str] = frozenset({
    "openai", "anthropic", "gcp.gen_ai", "gcp.vertex_ai", "gcp.gemini",
    "aws.bedrock", "azure.ai.openai", "azure.ai.inference", "cohere", "mistral_ai",
    "deepseek", "groq", "ollama", "perplexity", "xai", "ibm.watsonx.ai",
})

# 2026-11 已从 gen_ai.system 更名；被弃用的旧键
DEPRECATED_KEYS: Dict[str, str] = {
    "gen_ai.system": "gen_ai.provider.name",
    "gen_ai.usage.cache_creation.input_tokens": "gen_ai.usage.cache_write.input_tokens",
}

# 指标名（v0.1.0 的新命名；旧名会指出替代）
METRIC_NAMES: FrozenSet[str] = frozenset({
    "gen_ai.client.inference.duration",
    "gen_ai.client.inference.time_to_first_chunk",
    "gen_ai.client.inference.time_per_output_chunk",
    "gen_ai.client.inference.usage.input_tokens",
    "gen_ai.client.inference.usage.output_tokens",
    "gen_ai.client.inference.usage.cache_read.input_tokens",
    "gen_ai.client.inference.usage.cache_write.input_tokens",
    "gen_ai.client.inference.usage.reasoning.output_tokens",
    "gen_ai.client.operation.duration",
    "gen_ai.client.token.usage",
    "gen_ai.invoke_agent.duration",
    "gen_ai.execute_tool.duration",
    "gen_ai.server.request.duration",
    "gen_ai.server.time_to_first_token",
    "gen_ai.server.time_per_output_token",
    "mcp.tool.call.duration",
    "mcp.session.duration",
})

# 内容型属性（Opt-In）：默认不导出到基础设施后端
CONTENT_KEYS: FrozenSet[str] = frozenset({
    A.INPUT_MESSAGES, A.OUTPUT_MESSAGES, A.SYSTEM_INSTRUCTIONS,
    A.TOOL_CALL_ARGUMENTS, A.TOOL_CALL_RESULT,
})


def operation_of(span) -> str:
    """取 span 的操作名。

    规范里 gen_ai.operation.name 是 Required，但现实中大量埋点只按 span 名
    约定（`chat gpt-4o`）而漏了属性。这里**不做猜测**：没有属性就返回空串，
    让符合性评分把它判成 C 级缺失，而不是从 span 名里「读心」。
    """
    return str(span.attributes.get(A.OPERATION_NAME, "") or "")


def is_agent_operation(op: Optional[str]) -> bool:
    return op in AGENT_OPERATIONS


def is_model_operation(op: Optional[str]) -> bool:
    return op in MODEL_OPERATIONS


def requires_genai_kind(op: Optional[str]) -> bool:
    """哪些操作必须带 gen_ai 语义。execute_tool 例外（纯本地工具也可有）。"""
    return op in OPERATIONS


def span_name_for(operation: str, attributes: Dict[str, object]) -> str:
    """按规范拼 span 名（SHOULD 级规则，用于修复建议）。"""
    if operation in ("chat", "text_completion", "generate_content", "embeddings"):
        model = attributes.get(A.REQUEST_MODEL) or "unknown-model"
        return "%s %s" % (operation, model)
    if operation == "execute_tool":
        return "execute_tool %s" % (attributes.get(A.TOOL_NAME) or "unknown_tool")
    if operation in AGENT_OPERATIONS:
        return "%s %s" % (operation, attributes.get(A.AGENT_NAME) or "unknown_agent")
    if operation == "invoke_workflow":
        return "invoke_workflow %s" % (attributes.get(A.WORKFLOW_NAME) or "unknown_workflow")
    if operation == "retrieval":
        return "retrieval %s" % (attributes.get(A.DATA_SOURCE_ID) or "unknown_source")
    if operation == "plan":
        return "plan %s" % (attributes.get(A.AGENT_NAME) or "unknown_agent")
    return operation or "unknown"
