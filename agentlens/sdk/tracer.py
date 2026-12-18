"""最小可用 Tracer：用 `with tracer.span(...)` 产出符合语义约定的 span。

设计取舍：
  - **不引入 opentelemetry-sdk**。真实项目当然应该用官方 SDK；
    这个 tracer 的用途是「演示 + 测试 + 零依赖嵌入」，
    字段名与规范 1:1 对应，方便对照。
  - **上下文用 `contextvars` 而不是 thread-local**，asyncio 任务之间才不会串。
  - `session` 里每条 span 记一次 `Tracer.spans()`，可以批量导出。
"""
from __future__ import annotations

import contextvars
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Dict, Iterator, List, Optional

from ..contract.model import Span, SpanKind, StatusCode
from ..contract.trace_context import TraceContext, new_span_id, new_trace_id
from ..semconv.attributes import A


@dataclass
class SpanContext:
    trace_id: str
    span_id: str


_CURRENT: contextvars.ContextVar[Optional[SpanContext]] = contextvars.ContextVar(
    "agentlens_current_span", default=None)


class Tracer:
    def __init__(self, *, service: str, provider: str = "agentlens",
                 conversation_id: str = "", max_spans: int = 100_000) -> None:
        self.service = service
        self.provider = provider
        self.conversation_id = conversation_id or new_trace_id()
        self.max_spans = max_spans
        self._spans: List[Span] = []

    # ------------------------------------------------------------------ 上下文
    @contextmanager
    def trace(self) -> Iterator[TraceContext]:
        """开一条 trace；块内没有显式 parent 的 span 都挂在它下面。"""
        ctx = TraceContext(new_trace_id(), new_span_id())
        token = _CURRENT.set(SpanContext(ctx.trace_id, ctx.span_id))
        try:
            yield ctx
        finally:
            _CURRENT.reset(token)

    def current(self) -> Optional[SpanContext]:
        return _CURRENT.get()

    # ------------------------------------------------------------------ 开 span
    @contextmanager
    def span(self, name: str, *, operation: str, kind: SpanKind,
             attributes: Optional[Dict[str, Any]] = None,
             parent: Optional[SpanContext] = None) -> Iterator[Span]:
        ctx = parent or _CURRENT.get() or SpanContext(new_trace_id(), new_span_id())
        span = Span(
            trace_id=ctx.trace_id,
            span_id=new_span_id(),
            parent_span_id=ctx.span_id,
            name=name, kind=kind,
            start_ns=0,
            attributes={A.OPERATION_NAME: operation,
                        A.PROVIDER_NAME: self.provider,
                        **(attributes or {})},
            resource={"service.name": self.service},
        )
        span.start_ns = _now()
        token = _CURRENT.set(SpanContext(span.trace_id, span.span_id))
        try:
            yield span
        except BaseException as exc:      # noqa: BLE001
            span.status_code = StatusCode.ERROR
            span.attributes.setdefault(A.ERROR_TYPE, type(exc).__name__)
            span.status_message = str(exc)
            span.end_ns = _now()
            self._record(span)
            raise
        else:
            if span.status_code is StatusCode.UNSET:
                span.status_code = StatusCode.OK
            span.end_ns = _now()
            self._record(span)
        finally:
            _CURRENT.reset(token)

    # ------------------------------------------------------------------ 便捷
    def agent(self, name: str, *, agent_id: str = "", **extra) -> "contextmanager":
        attrs = {A.AGENT_NAME: name, A.CONVERSATION_ID: self.conversation_id}
        if agent_id:
            attrs[A.AGENT_ID] = agent_id
        attrs.update(extra)
        return self.span("invoke_agent %s" % name, operation="invoke_agent",
                         kind=SpanKind.INTERNAL, attributes=attrs)

    def chat(self, model: str, *, input_tokens: int = 0, output_tokens: int = 0,
             **extra) -> "contextmanager":
        attrs = {A.REQUEST_MODEL: model, A.RESPONSE_MODEL: model,
                 A.CONVERSATION_ID: self.conversation_id}
        if input_tokens:
            attrs[A.USAGE_INPUT_TOKENS] = input_tokens
        if output_tokens:
            attrs[A.USAGE_OUTPUT_TOKENS] = output_tokens
        attrs.update(extra)
        return self.span("chat %s" % model, operation="chat",
                         kind=SpanKind.CLIENT, attributes=attrs)

    def tool(self, name: str, *, call_id: str = "", **extra) -> "contextmanager":
        attrs = {A.TOOL_NAME: name}
        if call_id:
            attrs[A.TOOL_CALL_ID] = call_id
        attrs.update(extra)
        return self.span("execute_tool %s" % name, operation="execute_tool",
                         kind=SpanKind.INTERNAL, attributes=attrs)

    def _record(self, span: Span) -> None:
        if len(self._spans) < self.max_spans:
            self._spans.append(span)

    # ------------------------------------------------------------------ 读取
    def spans(self) -> List[Span]:
        return list(self._spans)

    def drain(self) -> List[Span]:
        out, self._spans = self._spans, []
        return out

    def clear(self) -> None:
        self._spans.clear()


def _now() -> int:
    import time

    return time.time_ns()
