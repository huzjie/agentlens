"""doctor 组：semconv —— 属性键表、要求、符合性评分。"""
from __future__ import annotations

from ..contract.model import Span, SpanKind
from ..semconv import A, OPERATIONS, grade_span, grade_spans, requirements_for
from ..semconv.attributes import span_name_for, DEPRECATED_KEYS
from ..semconv.requirements import known_operations
from .registry import register


@register("semconv", "语义约定要求与评分")
def operation_catalog_is_consistent() -> tuple:
    known = set(known_operations())
    ok = known == set(OPERATIONS) and "invoke_agent" in known and \
        "execute_tool" in known
    return ok, "已知操作 %d 个" % len(known)


@register("semconv")
def requirements_have_operation_name() -> tuple:
    missing = [op for op in OPERATIONS
               if A.OPERATION_NAME not in requirements_for(op).required]
    return not missing, "每条操作的 required 都含 gen_ai.operation.name"


@register("semconv")
def full_chat_span_grades_a() -> tuple:
    span = Span("t", "1", "", "chat gpt-4o", SpanKind.CLIENT, 1, 2,
                attributes={
                    A.OPERATION_NAME: "chat", A.PROVIDER_NAME: "openai",
                    A.REQUEST_MODEL: "gpt-4o", A.RESPONSE_MODEL: "gpt-4o-2024-08-06",
                    A.USAGE_INPUT_TOKENS: 100, A.USAGE_OUTPUT_TOKENS: 20,
                    A.RESPONSE_FINISH_REASONS: ["stop"], A.RESPONSE_ID: "chatcmpl-1",
                    A.CONVERSATION_ID: "c1",
                })
    g = grade_span(span)
    return g.grade == "A" and g.passed, "完整 chat span 得 %s（%.0f）" % (g.grade, g.score)


@register("semconv")
def missing_required_is_flagged() -> tuple:
    span = Span("t", "1", "", "chat", SpanKind.CLIENT, 1, 2,
                attributes={A.OPERATION_NAME: "chat"})
    g = grade_span(span)
    kinds = {f.kind for f in g.findings}
    ok = (not g.passed) and "missing-required" in kinds and g.score < 60
    return ok, "缺 provider/model 被判 %s 级" % g.grade


@register("semconv")
def deprecated_key_is_penalized() -> tuple:
    span = Span("t", "1", "", "chat gpt-4o", SpanKind.CLIENT, 1, 2,
                attributes={
                    A.OPERATION_NAME: "chat", "gen_ai.system": "openai",
                    A.REQUEST_MODEL: "gpt-4o",
                })
    g = grade_span(span)
    return any(f.kind == "deprecated-key" for f in g.findings), \
        "gen_ai.system 被提示改用 %s" % DEPRECATED_KEYS["gen_ai.system"]


@register("semconv")
def span_name_and_kind_are_checked() -> tuple:
    span = Span("t", "1", "", "my-random-name", SpanKind.INTERNAL, 1, 2,
                attributes={
                    A.OPERATION_NAME: "chat", A.PROVIDER_NAME: "openai",
                    A.REQUEST_MODEL: "gpt-4o",
                })
    kinds = {f.kind for f in grade_span(span).findings}
    return {"span-name", "span-kind"} <= kinds, "名字与 Kind 偏离被检出"


@register("semconv")
def span_name_helper_matches_spec() -> tuple:
    ok = (span_name_for("chat", {A.REQUEST_MODEL: "gpt-4o"}) == "chat gpt-4o"
          and span_name_for("execute_tool", {A.TOOL_NAME: "search"})
          == "execute_tool search"
          and span_name_for("invoke_agent", {A.AGENT_NAME: "planner"})
          == "invoke_agent planner")
    return ok, "span 名模板对照规范"


@register("semconv")
def grading_report_has_stable_shape() -> tuple:
    spans = [Span("t", "1", "", "chat gpt-4o", SpanKind.CLIENT, 1, 2,
                  attributes={A.OPERATION_NAME: "chat",
                              A.PROVIDER_NAME: "openai",
                              A.REQUEST_MODEL: "gpt-4o"})]
    report = grade_spans(spans)
    ok = {"total", "average", "grade", "by_grade", "by_operation",
          "findings", "worst"} <= set(report)
    return ok, "评分报告字段完整（total=%d）" % report["total"]


@register("semconv")
def empty_input_does_not_crash() -> tuple:
    report = grade_spans([])
    return report["total"] == 0 and report["grade"] == "A", "空输入返回空报告"
