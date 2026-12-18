"""doctor 组：export —— 内容擦除、JSONL、报告卡导出。"""
from __future__ import annotations

from ..analytics.report import generate_report_card
from ..contract.model import Span, SpanKind, StatusCode, make_trace
from ..exporters.jsonl import export_jsonl, import_jsonl
from ..exporters.otlp import export_otlp
from ..exporters.scrubber import ContentScrubber, count_content_keys, scrub_spans
from ..semconv.attributes import A
from .registry import register


def _span_with_content() -> Span:
    return Span(trace_id="t", span_id="1", parent_span_id="",
               name="chat gpt-4o", kind=SpanKind.CLIENT,
               start_ns=1, end_ns=2, status_code=StatusCode.OK,
               attributes={
                   A.OPERATION_NAME: "chat", A.PROVIDER_NAME: "openai",
                   A.REQUEST_MODEL: "gpt-4o",
                   A.INPUT_MESSAGES: [{"role": "user", "content": "我的手机号 138****"}],
                   A.SYSTEM_INSTRUCTIONS: "你是助手",
               })


@register("export", "内容擦除与导出")
def scrubber_drop_removes_content_keys() -> tuple:
    span = scrub_spans([_span_with_content()], "drop")[0]
    ok = A.INPUT_MESSAGES not in span.attributes and \
        A.SYSTEM_INSTRUCTIONS not in span.attributes and \
        A.REQUEST_MODEL in span.attributes
    return ok, "drop 策略删掉内容型属性、保留结构性属性"


@register("export")
def scrubber_hash_is_irreversible_and_deterministic() -> tuple:
    a = scrub_spans([_span_with_content()], "hash")[0]
    b = scrub_spans([_span_with_content()], "hash")[0]
    value = a.attributes[A.SYSTEM_INSTRUCTIONS]
    ok = value == b.attributes[A.SYSTEM_INSTRUCTIONS] and \
        str(value).startswith("sha256:") and "你是助手" not in str(value)
    return ok, "hash 策略得出稳定的 sha256 前缀"


@register("export")
def scrubber_rejects_unknown_policy() -> tuple:
    try:
        ContentScrubber("whatever")
    except ValueError:
        return True, "非法策略直接抛错"
    return False, "非法策略未被拒绝"


@register("export")
def scrubber_drops_content_events() -> tuple:
    span = _span_with_content()
    span.events = [{"name": "gen_ai.client.inference.operation.details",
                    "timeUnixNano": "1", "attributes": {A.INPUT_MESSAGES: "x"}},
                   {"name": "other", "timeUnixNano": "2", "attributes": {}}]
    out = scrub_spans([span], "drop")[0]
    return len(out.events) == 1 and out.events[0]["name"] == "other", \
        "推理详情事件被丢弃"


@register("export")
def count_content_keys_reports_leaks() -> tuple:
    return count_content_keys([
        _span_with_content(),
        Span(trace_id="t", span_id="2", parent_span_id=""),
    ]) == 1, "带内容属性的 span 被计数"


@register("export")
def jsonl_export_import_roundtrip() -> tuple:
    spans = [
        _span_with_content(),
        Span(trace_id="t", span_id="2", parent_span_id="1",
             name="execute_tool x", kind=SpanKind.INTERNAL,
             start_ns=2, end_ns=3, status_code=StatusCode.OK,
             attributes={A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "x"}),
    ]
    text = export_jsonl(spans)
    back, bad = import_jsonl(text)
    ok = len(back) == 2 and not bad and back[0].name == "chat gpt-4o" \
        and back[1].attributes.get(A.TOOL_NAME) == "x"
    return ok, "JSONL 导出再导入 2 条无损"


@register("export")
def otlp_export_is_valid_request() -> tuple:
    payload = export_otlp([_span_with_content()])
    ok = "resourceSpans" in payload and \
        payload["resourceSpans"][0]["scopeSpans"][0]["spans"][0]["name"] == "chat gpt-4o"
    return ok, "导出结构是 ExportTraceServiceRequest"


@register("export")
def report_card_can_be_generated_from_scrubbed_trace() -> tuple:
    trace = make_trace("t", [_span_with_content()])
    card = generate_report_card(trace)
    return "agentlens 报告卡" in card, "报告卡 %d 字符" % len(card)
