"""doctor 组：contract —— trace 上下文、模型、规范化 JSON。"""
from __future__ import annotations

from ..contract import (
    TraceContext, format_traceparent, parse_traceparent, new_trace_id,
    new_span_id, Span, SpanKind, StatusCode, make_trace, canonical_json,
    content_hash,
)
from ..contract.errors import TraceContextError
from ..contract.trace_context import clamp_tracestate
from .registry import register

_TID = "0af7651916cd43dd8448eb211c80319c"
_SID = "b7ad6b7169203331"


@register("contract", "trace 上下文 / 句柄")
def new_ids_are_valid_hex() -> tuple:
    tid, sid = new_trace_id(), new_span_id()
    ok = bool(format_traceparent(tid, sid)) and len(tid) == 32 and len(sid) == 16
    return ok, "新 trace id 长度 %d、span id 长度 %d" % (len(tid), len(sid))


@register("contract")
def roundtrip_traceparent() -> tuple:
    tp = format_traceparent(_TID, _SID, 1)
    tid, sid, flags = parse_traceparent(tp)
    return (tid, sid, flags) == (_TID, _SID, 1), tp


@register("contract")
def rejects_bad_traceparents() -> tuple:
    bad_values = [
        "", "00-zz-" + _SID + "-01",
        "00-" + "0" * 32 + "-" + _SID + "-01",
        "00-" + _TID + "-" + "0" * 16 + "-01",
        "ff-" + _TID + "-" + _SID + "-01",
        "00-" + _TID + "-" + _SID + "-01-extra-段",
        "00-" + _TID + "-" + _SID + "-0g",
    ]
    rejected = 0
    for value in bad_values:
        try:
            parse_traceparent(value)
        except TraceContextError:
            rejected += 1
    return rejected == len(bad_values), "%d/%d 非法输入被拒" % (rejected, len(bad_values))


@register("contract")
def future_version_extra_fields_are_tolerated() -> tuple:
    # 规范：version != 00 时后面允许追加字段（前向兼容）
    tp = "01-%s-%s-01-extra-field" % (_TID, _SID)
    tid, sid, flags = parse_traceparent(tp)
    return tid == _TID and sid == _SID and flags == 1, \
        "version>00 的追加字段被容忍（前向兼容）"


@register("contract")
def meta_roundtrip_puts_context_in_params() -> tuple:
    ctx = TraceContext(_TID, _SID, 1, "vendor=1")
    msg = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
           "params": {"name": "search", "_meta": ctx.to_meta()}}
    from ..contract.trace_context import parse_meta

    got = parse_meta(msg["params"]["_meta"])
    ok = got is not None and got.trace_id == _TID and got.span_id == _SID
    return ok, "traceparent 落在 params._meta，不在 HTTP header"


@register("contract")
def tracestate_is_clamped() -> tuple:
    long_state = ",".join("k%d=v%d" % (i, i) for i in range(80))
    clamped = clamp_tracestate(long_state, 512)
    return len(clamped) <= 512 and clamped, "超长 tracestate 截到 %d 字节" % len(clamped)


@register("contract")
def trace_hierarchy_separates_orphans() -> tuple:
    a = Span("t", "1", "", "root")
    b = Span("t", "2", "1", "child")
    c = Span("t", "3", "zzz", "orphan")     # 父不存在
    trace = make_trace("t", [a, b, c])
    ok = len(trace.roots) == 1 and len(trace.orphans) == 1 and \
        trace.children.get("1") == ["2"]
    return ok, "孤儿 span 不回填成根"


@register("contract")
def canonical_json_is_order_independent() -> tuple:
    return canonical_json({"b": 1, "a": 2}) == canonical_json({"a": 2, "b": 1}), \
        content_hash({"a": 1}) == content_hash({"a": 1})


@register("contract")
def span_duration_never_negative() -> tuple:
    span = Span("t", "1", start_ns=100, end_ns=50)
    return span.duration_ms == 0.0 and span.failed is False, "end < start 时夹到 0"
