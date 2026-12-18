"""doctor 组：mcp —— `_meta` 透传与观测记录。"""
from __future__ import annotations

from ..contract.trace_context import TraceContext
from ..contract.model import SpanKind, StatusCode
from ..mcp.observe import McpOtelRecorder
from ..mcp.propagate import extract, has_trace, inject, strip
from .registry import register

_TID = "0af7651916cd43dd8448eb211c80319c"
_SID = "b7ad6b7169203331"


def _msg() -> dict:
    return {"jsonrpc": "2.0", "id": 7, "method": "tools/call",
            "params": {"name": "search", "arguments": {"q": "x"}}}


@register("mcp", "_meta 透传与观测")
def inject_puts_traceparent_into_params_meta() -> tuple:
    ctx = TraceContext(_TID, _SID, 1)
    msg = inject(_msg(), ctx)
    meta = msg["params"]["_meta"]
    ok = meta.get("traceparent") == "00-%s-%s-01" % (_TID, _SID) and has_trace(msg)
    return ok, "traceparent 落在 params._meta（SEP-414：键不带 DNS 前缀）"


@register("mcp")
def extract_roundtrips_injected_context() -> tuple:
    ctx = TraceContext(_TID, _SID, 1, "vendor=x")
    msg = inject(_msg(), ctx)
    got = extract(msg)
    return got is not None and got.trace_id == _TID and got.span_id == _SID \
        and got.tracestate == "vendor=x", "注入的上下文可被原样解回"


@register("mcp")
def extract_bad_traceparent_returns_none() -> tuple:
    msg = _msg()
    msg["params"]["_meta"] = {"traceparent": "not-a-traceparent"}
    return extract(msg) is None, "非法 traceparent 被容忍（返回 None 而不是炸）"


@register("mcp")
def strip_removes_only_trace_keys() -> tuple:
    ctx = TraceContext(_TID, _SID, 1)
    msg = inject(_msg(), ctx)
    msg["params"]["_meta"]["custom"] = "keep"
    strip(msg)
    meta = msg["params"]["_meta"]
    ok = "traceparent" not in meta and meta.get("custom") == "keep"
    return ok, "strip 只删 trace 相关键，保留其它 _meta"


@register("mcp")
def recorder_builds_child_span_of_meta_parent() -> tuple:
    ctx = TraceContext(_TID, _SID, 1)
    rec = McpOtelRecorder(service="svc")
    parent = rec.begin_request(inject(_msg(), ctx))
    span = rec.tool_call("search", request_id=7, parent=parent)
    rec.finish(span, ok=True)
    ok = span.trace_id == _TID and span.parent_span_id == _SID and \
        span.attributes.get("gen_ai.tool.name") == "search" and \
        span.attributes.get("mcp.method.name") == "tools/call" and \
        span.status_code is StatusCode.OK
    return ok, "服务端 span 以 _meta 里的 span 为父（同一 trace）"


@register("mcp")
def recorder_without_meta_starts_new_trace() -> tuple:
    rec = McpOtelRecorder(service="svc")
    parent = rec.begin_request(_msg())
    span = rec.tool_call("search", parent=parent)
    rec.finish(span, ok=True)
    return len(span.trace_id) == 32 and span.trace_id == parent.trace_id, \
        "没有 _meta 时新建 trace 并挂到环境父级"


@register("mcp")
def recorder_marks_tool_error() -> tuple:
    rec = McpOtelRecorder(service="svc")
    span = rec.tool_call("search")
    rec.finish(span, ok=False, error_type="tool_error", error_message="boom")
    return span.failed and span.attributes.get("error.type") == "tool_error", \
        "失败的工具调用带 error.type 与 ERROR 状态"


@register("mcp")
def recorder_kind_for_span_is_internal() -> tuple:
    rec = McpOtelRecorder(service="svc")
    span = rec.tool_call("search")
    return span.kind is SpanKind.INTERNAL, "本地工具执行 span 为 INTERNAL"
