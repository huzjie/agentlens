"""MCP 调用的观测记录：把一次 JSON-RPC 往返变成 span。

对象语义对齐语义约定里的 MCP 章节：
  - CLIENT span：`{mcp.method.name} {target}`，Kind=CLIENT
  - SERVER span：同名，Kind=SERVER，**以 `_meta` 里解出的上下文为父**
  - 属性：mcp.method.name（Required）、gen_ai.tool.name（tools/call 时条件必需）、
    jsonrpc.request.id、mcp.protocol.version、mcp.session.id、error.type
  - 工具执行失败（result.isError=true）→ status ERROR，error.type=tool_error

两个关键概念一定要分清：
  - **remote parent**（来自 `_meta`）：真正把 trace 接起来的父子关系。
    入站消息里 traceparent 的 span-id 就是「调用方那条 span」的 id。
  - **ambient parent**（进程内当前 span）：只在本进程有效。没有 `_meta` 时
    用它兜底，但**不能**跨信道乱挂（HTTP traceparent header 在 MCP 里只是
    一个 link，不是 parent）。

已知坑（写进 ADR-011）：stdio 桥必须原样转发消息体，否则 `_meta` 到不了
子进程，服务端就开了新 trace（孤儿）。
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from ..contract.model import Span, SpanKind, StatusCode
from ..contract.trace_context import TraceContext, new_span_id, new_trace_id
from ..semconv.attributes import A
from .propagate import extract, inject


@dataclass
class TraceHeader:
    """给 CLI 用的轻量上下文容器。"""

    context: TraceContext
    headers: Dict[str, str] = field(default_factory=dict)


class McpOtelRecorder:
    """纯记录器（不依赖 opentelemetry-sdk，只产出 Span 对象）。

    用法：
        rec = McpOtelRecorder(service="my-mcp-server")
        parent = rec.begin_request(message)         # 解 _meta（或开新 trace）
        child = parent.with_span()                  # 本进程这条 server span
        span = rec.start_tool_call("search", child)
        ...
        rec.finish(span, ok=True)
        spans = rec.drain()
    """

    def __init__(self, *, service: str = "mcp", protocol_version: str = "2025-06-18",
                 ambient: Optional[TraceContext] = None) -> None:
        self.service = service
        self.protocol_version = protocol_version
        self.ambient = ambient
        self._spans: List[Span] = []
        self._pending: Dict[str, Span] = {}

    # ---- 上下文 ----
    def begin_request(self, message: Dict[str, Any]) -> TraceContext:
        """从入站消息解出「调用方」上下文。

        解到 `_meta` → 返回它（它的 span_id 是调用方 span 的 id，用作父级）。
        解不到 → 若环境有父上下文则接在它下面，否则新建一条 trace。
        """
        ctx = extract(message)
        if ctx is not None:
            return ctx
        if self.ambient is not None:
            return self.ambient
        return TraceContext(new_trace_id(), new_span_id())

    # ---- span 起止 ----
    def start(self, name: str, *, operation: str, kind: SpanKind,
              parent: Optional[TraceContext], attributes: Optional[Dict[str, Any]] = None
              ) -> Span:
        """开一条 span；parent 是「父那条 span 的上下文」。"""
        base = parent or self.ambient
        if base is None:
            base = TraceContext(new_trace_id(), new_span_id())
        span = Span(
            trace_id=base.trace_id,
            span_id=new_span_id(),
            parent_span_id=base.span_id if (parent is not None or self.ambient is not None) else "",
            name=name,
            kind=kind,
            start_ns=time.time_ns(),
            attributes={
                A.OPERATION_NAME: operation,
                A.MCP_PROTOCOL_VERSION: self.protocol_version,
                **(attributes or {}),
            },
            resource={"service.name": self.service},
        )
        self._pending[span.span_id] = span
        self._spans.append(span)
        return span

    def finish(self, span: Span, *, ok: bool = True,
               error_type: str = "", error_message: str = "") -> Span:
        span.end_ns = time.time_ns()
        if ok:
            span.status_code = StatusCode.OK
        else:
            span.status_code = StatusCode.ERROR
            span.status_message = error_message
            span.attributes[A.ERROR_TYPE] = error_type or "tool_error"
        self._pending.pop(span.span_id, None)
        return span

    # ---- 便捷组合 ----
    def tool_call(self, tool_name: str, *, method: str = "tools/call",
                  request_id: Optional[Any] = None,
                  session_id: str = "",
                  parent: Optional[TraceContext] = None) -> Span:
        attrs: Dict[str, Any] = {A.MCP_METHOD_NAME: method,
                                 A.TOOL_NAME: tool_name}
        if request_id is not None:
            attrs[A.JSONRPC_REQUEST_ID] = str(request_id)
        if session_id:
            attrs[A.MCP_SESSION_ID] = session_id
        return self.start("%s %s" % (method, tool_name),
                          operation="execute_tool", kind=SpanKind.INTERNAL,
                          parent=parent, attributes=attrs)

    def outbound_message(self, message: Dict[str, Any],
                         context: TraceContext) -> Dict[str, Any]:
        """出站前把上下文注入到消息里。"""
        return inject(message, context)

    def drain(self) -> List[Span]:
        return list(self._spans)
