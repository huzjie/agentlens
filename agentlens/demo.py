"""示例数据：一条「像真的」的多智能体 trace。

刻意做了一点不完美：
  - 第二条 chat span 缺 `gen_ai.response.id`（Recommended）→ 评分 B 而不是 A
  - `search` 工具失败一次，且重试了 4 次 → 触发 retry-storm 与 tool-failure
  - 含 `gen_ai.input.messages` 内容属性 → 演示 scrubber 的用武之地
这样 `demo` 一跑就能让 `grade` / `anomalies` / `report` 都**有话可说**。
"""
from __future__ import annotations

from typing import List

from .semconv.attributes import A
from .contract.model import Span, SpanKind, StatusCode

_TID = "6f1c5a2b8d4e4f7a9c0b1d2e3f4a5b6c"
_MS = 1_000_000


def demo_spans(trace_id: str = _TID) -> List[Span]:
    t = 0
    spans: List[Span] = []

    def add(sid: str, parent: str, name: str, kind: SpanKind, start: int,
            dur: int, attrs: dict, status=StatusCode.OK) -> None:
        spans.append(Span(trace_id=trace_id, span_id=sid, parent_span_id=parent,
                          name=name, kind=kind,
                          start_ns=start * _MS, end_ns=(start + dur) * _MS,
                          status_code=status, attributes=attrs,
                          resource={"service.name": "demo-agent"},
                          scope="demo"))

    # 根：invoke_agent planner
    add("aa00000000000001", "", "invoke_agent planner", SpanKind.INTERNAL, t, 980,
        {A.OPERATION_NAME: "invoke_agent", A.AGENT_NAME: "planner",
         A.AGENT_ID: "agent-planner-1", A.CONVERSATION_ID: "conv-demo-001",
         A.AGENT_VERSION: "1.0.0"})
    # 第一次 chat（完整）
    add("aa00000000000002", "aa00000000000001", "chat gpt-4o", SpanKind.CLIENT, 0, 320,
        {A.OPERATION_NAME: "chat", A.PROVIDER_NAME: "openai",
         A.REQUEST_MODEL: "gpt-4o", A.RESPONSE_MODEL: "gpt-4o-2024-08-06",
         A.USAGE_INPUT_TOKENS: 12000, A.USAGE_OUTPUT_TOKENS: 420,
         A.USAGE_CACHE_READ: 9000, A.RESPONSE_FINISH_REASONS: ["tool_calls"],
         A.RESPONSE_ID: "chatcmpl-demo-1",
         A.INPUT_MESSAGES: [{"role": "user", "content": "查一下 Q3 的营收"}],
         A.SYSTEM_INSTRUCTIONS: "你是数据分析助手"})
    # 工具：search 失败后被重试 4 次
    for i in range(4):
        status = StatusCode.ERROR if i < 3 else StatusCode.OK
        attrs = {A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "search",
                 A.TOOL_CALL_ID: "call_%d" % i, A.TOOL_TYPE: "function",
                 A.TOOL_CALL_ARGUMENTS: {"q": "Q3 revenue"}}
        if status is StatusCode.ERROR:
            attrs[A.ERROR_TYPE] = "tool_error"
        add("aa0000000000001%x" % (i + 3), "aa00000000000001", "execute_tool search",
            SpanKind.INTERNAL, 330 + i * 60, 50, attrs, status)
    # 第二次 chat（刻意缺 RESPONSE_ID / CONVERSATION_ID，降为 B）
    add("aa00000000000009", "aa00000000000001", "chat gpt-4o", SpanKind.CLIENT, 600, 280,
        {A.OPERATION_NAME: "chat", A.PROVIDER_NAME: "openai",
         A.REQUEST_MODEL: "gpt-4o", A.RESPONSE_MODEL: "gpt-4o-2024-08-06",
         A.USAGE_INPUT_TOKENS: 14500, A.USAGE_OUTPUT_TOKENS: 610,
         A.USAGE_CACHE_READ: 12000, A.RESPONSE_FINISH_REASONS: ["stop"]})
    # 收尾（无异常）
    add("aa0000000000000a", "aa00000000000001", "execute_tool summarize",
        SpanKind.INTERNAL, 900, 60,
        {A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "summarize",
         A.TOOL_CALL_ID: "call_last", A.TOOL_TYPE: "function"})
    return spans
