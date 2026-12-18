"""doctor 组：collector —— OTLP 解码 / 编码对称性 / JSONL。"""
from __future__ import annotations

from ..collector.jsonl import read_jsonl, write_jsonl
from ..collector.otlp import (
    decode_payload, encode_payload, encode_span, attributes_to_dict,
    python_to_anyvalue, anyvalue_to_python,
)
from ..contract.model import Span, SpanKind, StatusCode
from .registry import register


def _payload() -> dict:
    return {
        "resourceSpans": [{
            "resource": {"attributes": [
                {"key": "service.name", "value": {"stringValue": "agent"}}]},
            "scopeSpans": [{
                "scope": {"name": "test", "version": "0.1"},
                "spans": [{
                    "traceId": "0af7651916cd43dd8448eb211c80319c",
                    "spanId": "b7ad6b7169203331",
                    "parentSpanId": "",
                    "name": "chat gpt-4o",
                    "kind": 3,
                    "startTimeUnixNano": "1000000",
                    "endTimeUnixNano": "2000000",
                    "status": {"code": 1},
                    "attributes": [
                        {"key": "gen_ai.operation.name", "value": {"stringValue": "chat"}},
                        {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "128"}},
                        {"key": "gen_ai.request.temperature",
                         "value": {"doubleValue": 0.2}},
                        {"key": "gen_ai.request.stream", "value": {"boolValue": True}},
                    ],
                    "events": [{"timeUnixNano": "1500000", "name": "evt",
                                "attributes": [
                                    {"key": "n", "value": {"intValue": "1"}}]}],
                }],
            }],
        }]
    }


@register("collector", "OTLP 解码与编码")
def decode_camel_case_and_hex_ids() -> tuple:
    spans = decode_payload(_payload())
    span = spans[0] if spans else None
    ok = span is not None and span.trace_id == "0af7651916cd43dd8448eb211c80319c" \
        and span.kind is SpanKind.CLIENT and span.status_code is StatusCode.OK \
        and span.start_ns == 1000000 and span.attributes.get(
            "gen_ai.usage.input_tokens") == 128
    return ok, "camelCase 键 / 十六进制 id / uint64 字符串都解对了"


@register("collector")
def resource_and_scope_are_carried() -> tuple:
    span = decode_payload(_payload())[0]
    return span.service == "agent" and span.scope == "test", \
        "service.name 与 scope 挂到了 span 上"


@register("collector")
def anyvalue_roundtrip() -> tuple:
    values = ["s", 42, 0.5, True, ["a", 1], {"k": "v"}]
    ok = all(anyvalue_to_python(python_to_anyvalue(v)) == v for v in values)
    return ok, "6 种标量/复合 AnyValue 往返一致"


@register("collector")
def encode_then_decode_preserves_span() -> tuple:
    span = decode_payload(_payload())[0]
    again = decode_payload(encode_payload([span]))[0]
    fields = ("trace_id", "span_id", "parent_span_id", "name", "kind",
              "start_ns", "end_ns", "status_code", "attributes", "service",
              "scope")
    ok = all(getattr(span, f) == getattr(again, f) for f in fields)
    return ok, "encode_payload -> decode_payload 无损"


@register("collector")
def flat_span_array_is_accepted() -> tuple:
    flat = {"traceId": "a" * 32, "spanId": "b" * 16, "name": "x", "kind": 1,
            "startTimeUnixNano": 1, "endTimeUnixNano": 3}
    spans = decode_payload([flat])
    return len(spans) == 1 and spans[0].name == "x", "扁平 span 数组也能解"


@register("collector")
def jsonl_skips_bad_lines() -> tuple:
    text = '\ufeff{"a":1}\nnot json\n{"a":2}\n'
    records, bad = read_jsonl(text)
    return len(records) == 2 and len(bad) == 1, \
        "BOM 被吞、坏行跳过（%d 坏）" % len(bad)


@register("collector")
def jsonl_write_then_read() -> tuple:
    records = [{"a": 1}, {"b": "中文"}]
    back, bad = read_jsonl(write_jsonl(records))
    return back == records and not bad, "JSONL 写出再读回一致"


@register("collector")
def attributes_to_dict_accepts_dict() -> tuple:
    return attributes_to_dict({"x": 1}) == {"x": 1}, "已是 dict 的属性表原样接受"
