"""OTLP JSON（ExportTraceServiceRequest）解码与编码。

边界（一定要记清楚，踩过的坑都在这）：
  - 键名是 **camelCase**：`traceId` 不是 `trace_id`；`parentSpanId` 不是 `parent_span_id`。
  - `id` 是 **十六进制字符串**，不是 base64（JP 协议才是 base64）。
  - `startTimeUnixNano` 是 **字符串**（uint64 超过 JS 安全整数范围），不是数字。
  - `kind` 是整数枚举 0..5（SPECIFIED → INTERNAL → SERVER → CLIENT → PRODUCER → CONSUMER）。
  - `status.code` 是 0=UNSET / 1=OK / 2=ERROR。
  - `attributes` 是 OTLP AnyValue 列表 `[{key, value: {stringValue: ...}}]`。

decode 与 encode 必须对称（round-trip 无损），所以两边的规则都写在这一个文件里。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..contract.errors import AgentLensError
from ..contract.model import Span, SpanKind, StatusCode
from .errors import DecodeError

# OTLP AnyValue 的字段名 -> 内部 Python 类型
_SCALAR_KEYS = ("stringValue", "intValue", "doubleValue", "boolValue",
                "bytesValue", "arrayValue", "kvlistValue")


def anyvalue_to_python(value: Dict[str, Any]) -> Any:
    """把 OTLP AnyValue 解成 Python 值。"""
    if not isinstance(value, dict):
        return value
    if "stringValue" in value:
        return value["stringValue"]
    if "intValue" in value:
        raw = value["intValue"]
        try:
            return int(raw)
        except (TypeError, ValueError):
            return raw
    if "doubleValue" in value:
        try:
            return float(value["doubleValue"])
        except (TypeError, ValueError):
            return value["doubleValue"]
    if "boolValue" in value:
        return bool(value["boolValue"])
    if "bytesValue" in value:
        return value["bytesValue"]
    if "arrayValue" in value:
        arr = value["arrayValue"] or {}
        return [anyvalue_to_python(v) for v in (arr.get("values") or [])]
    if "kvlistValue" in value:
        kv = value["kvlistValue"] or {}
        return {str(item.get("key", "")): anyvalue_to_python(item.get("value") or {})
                for item in (kv.get("values") or [])}
    return None


def python_to_anyvalue(value: Any) -> Dict[str, Any]:
    if isinstance(value, bool):
        return {"boolValue": value}
    if isinstance(value, int):
        return {"intValue": str(value)}
    if isinstance(value, float):
        return {"doubleValue": value}
    if isinstance(value, (list, tuple)):
        return {"arrayValue": {"values": [python_to_anyvalue(v) for v in value]}}
    if isinstance(value, dict):
        return {"kvlistValue": {"values": [
            {"key": str(k), "value": python_to_anyvalue(v)} for k, v in value.items()]}}
    if value is None:
        return {"stringValue": ""}
    return {"stringValue": str(value)}


def attributes_to_dict(attrs: Any) -> Dict[str, Any]:
    """OTLP 属性列表 -> 扁平的 {key: value}。

    也容忍已经展开的 dict（很多手工构造的测试数据直接写 dict），
    免得为了「规范」而拒绝一份本来能用的数据。
    """
    if isinstance(attrs, dict):
        return dict(attrs)
    out: Dict[str, Any] = {}
    for item in attrs or []:
        if not isinstance(item, dict) or "key" not in item:
            continue
        out[str(item["key"])] = anyvalue_to_python(item.get("value") or {})
    return out


def decode_events(events: Any) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for ev in events or []:
        if not isinstance(ev, dict):
            continue
        out.append({
            "timeUnixNano": str(ev.get("timeUnixNano", "0")),
            "name": str(ev.get("name", "")),
            "attributes": attributes_to_dict(ev.get("attributes")),
        })
    return out


def decode_span(span: Dict[str, Any], resource: Dict[str, Any],
                scope: str = "") -> Span:
    status = span.get("status") or {}
    if isinstance(status, dict):
        code = StatusCode.from_otlp(status.get("code", 0))
        message = str(status.get("message", "") or "")
    else:
        code, message = StatusCode.from_otlp(status), ""
    return Span(
        trace_id=str(span.get("traceId", "")),
        span_id=str(span.get("spanId", "")),
        parent_span_id=str(span.get("parentSpanId", "") or ""),
        name=str(span.get("name", "")),
        kind=SpanKind.from_otlp(span.get("kind", 0)),
        start_ns=_to_int(span.get("startTimeUnixNano", 0)),
        end_ns=_to_int(span.get("endTimeUnixNano", 0)),
        status_code=code,
        status_message=message,
        attributes=attributes_to_dict(span.get("attributes")),
        events=decode_events(span.get("events")),
        resource=dict(resource or {}),
        scope=scope,
    )


def _to_int(value: Any) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return 0


def decode_payload(payload: Dict[str, Any]) -> List[Span]:
    """解码 OTLP JSON ExportTraceServiceRequest。

    也接受「已经是扁平 span 的数组」这种简化输入（自研埋点常用），
    这是有意的宽容：先让数据能进来，再在符合性评分里挑毛病。
    """
    if isinstance(payload, list):
        return [_flat_to_span(p) for p in payload if isinstance(p, dict)]
    if not isinstance(payload, dict):
        raise DecodeError("OTLP payload 必须是对象或数组")
    if "resourceSpans" not in payload:
        # 扁平的单个 span 对象
        if "spanId" in payload or "traceId" in payload:
            return [_flat_to_span(payload)]
        raise DecodeError("不是 OTLP：缺少 resourceSpans")

    spans: List[Span] = []
    for rs in payload.get("resourceSpans") or []:
        resource = attributes_to_dict((rs.get("resource") or {}).get("attributes"))
        for ss in rs.get("scopeSpans") or rs.get("instrumentationLibrarySpans") or []:
            scope = str((ss.get("scope") or {}).get("name", "") or
                        (ss.get("instrumentationLibrary") or {}).get("name", "") or "")
            for raw in ss.get("spans") or []:
                if isinstance(raw, dict):
                    spans.append(decode_span(raw, resource, scope))
    return spans


def _flat_to_span(data: Dict[str, Any]) -> Span:
    return Span.from_dict(data)


def encode_span(span: Span) -> Dict[str, Any]:
    """Span -> OTLP JSON span 对象（与 decode_span 对称）。"""
    return {
        "traceId": span.trace_id,
        "spanId": span.span_id,
        "parentSpanId": span.parent_span_id,
        "name": span.name,
        "kind": span.kind.to_otlp(),
        "startTimeUnixNano": str(span.start_ns),
        "endTimeUnixNano": str(span.end_ns),
        "status": {"code": span.status_code.to_otlp(), "message": span.status_message},
        "attributes": [{"key": k, "value": python_to_anyvalue(v)}
                       for k, v in span.attributes.items()],
        "events": [{"timeUnixNano": str(ev.get("timeUnixNano", "0")),
                    "name": ev.get("name", ""),
                    "attributes": [{"key": k, "value": python_to_anyvalue(v)}
                                   for k, v in (ev.get("attributes") or {}).items()]}
                   for ev in span.events],
    }


def encode_payload(spans: List[Span], *, scope: str = "",
                   version: str = "1.0.0",
                   resource: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Span 列表 -> 规范的 ExportTraceServiceRequest（按 resource+scope 分组）。

    `scope` 缺省时用 span 自己带的 scope（没有才落到 "agentlens"）——
    否则 decode -> encode -> decode 会把原始 scope 名冲掉，
    round-trip 就不再无损了。
    """
    groups: Dict[str, List[Span]] = {}
    for span in spans:
        res = span.resource or resource or {}
        key = (__import__("json").dumps(res, sort_keys=True, default=str),
               getattr(span, "scope", "") or scope)
        groups.setdefault(key, []).append(span)
    out_resource_spans = []
    for (res_key, scope_name), group in groups.items():
        res = group[0].resource or resource or {}
        out_resource_spans.append({
            "resource": {"attributes": [
                {"key": k, "value": python_to_anyvalue(v)} for k, v in res.items()]},
            "scopeSpans": [{
                "scope": {"name": scope_name or "agentlens", "version": version},
                "spans": [encode_span(s) for s in group],
            }],
        })
    return {"resourceSpans": out_resource_spans}
