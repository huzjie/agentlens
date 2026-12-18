"""doctor 组：sdk —— 埋点 Tracer 的产出是否符合约定。"""
from __future__ import annotations

from ..contract.model import SpanKind, StatusCode
from ..sdk import Tracer
from ..semconv import grade_spans
from ..semconv.attributes import A
from .registry import register


def _run() -> list:
    tracer = Tracer(service="doc-agent", provider="openai")
    with tracer.trace():
        with tracer.agent("planner") as agent:
            with tracer.chat("gpt-4o", input_tokens=100, output_tokens=20):
                pass
            with tracer.tool("search", call_id="call_1"):
                pass
    return tracer.spans()


@register("sdk", "埋点 Tracer")
def tracer_emits_three_spans_in_one_trace() -> tuple:
    spans = _run()
    ok = len(spans) == 3 and len({s.trace_id for s in spans}) == 1
    return ok, "agent + chat + tool 产出 3 条 span，同一条 trace"


@register("sdk")
def tracer_links_parent_child() -> tuple:
    spans = _run()
    by_name = {s.attributes.get(A.OPERATION_NAME): s for s in spans}
    ok = by_name["chat"].parent_span_id == by_name["invoke_agent"].span_id \
        and by_name["execute_tool"].parent_span_id == by_name["invoke_agent"].span_id
    return ok, "chat / tool 的父级都是 agent"


@register("sdk")
def tracer_spans_conform_to_semconv() -> tuple:
    report = grade_spans(_run())
    return report["grade"] in ("A", "B"), \
        "自动埋点得分 %.1f（%s 级，共 %d 条）" % (
            report["average"], report["grade"], report["total"])


@register("sdk")
def tracer_marks_exceptions_as_error() -> tuple:
    tracer = Tracer(service="svc")
    try:
        with tracer.trace():
            with tracer.tool("boom") as span:
                raise RuntimeError("炸了")
    except RuntimeError:
        pass
    spans = tracer.spans()
    return spans[0].status_code is StatusCode.ERROR and \
        spans[0].attributes.get(A.ERROR_TYPE) == "RuntimeError", \
        "抛异常自动标 ERROR + error.type"


@register("sdk")
def tracer_sets_provider_and_operation() -> tuple:
    spans = _run()
    chat = next(s for s in spans if s.operation == "chat")
    ok = chat.attributes.get(A.PROVIDER_NAME) == "openai" and \
        chat.attributes.get(A.OPERATION_NAME) == "chat"
    return ok, "provider.name 与 operation.name 自动写入（chat span 上确认）"


@register("sdk")
def tracer_drain_empties_buffer() -> tuple:
    tracer = Tracer(service="svc")
    with tracer.trace():
        with tracer.tool("x"):
            pass
    first = tracer.drain()
    return len(first) == 1 and not tracer.spans(), "drain 取走并清空缓冲"
