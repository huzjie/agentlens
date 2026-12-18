from __future__ import annotations

import unittest

from agentlens.contract.model import Span, SpanKind
from agentlens.semconv import (
    A, OPERATIONS, grade_span, grade_spans, is_agent_operation,
    is_model_operation, operation_of, requirements_for, span_name_for,
    summarize,
)
from agentlens.semconv.attributes import DEPRECATED_KEYS, span_name_for as _snf


def chat_span(**overrides):
    attrs = {
        A.OPERATION_NAME: "chat", A.PROVIDER_NAME: "openai",
        A.REQUEST_MODEL: "gpt-4o", A.RESPONSE_MODEL: "gpt-4o-2024-08-06",
        A.USAGE_INPUT_TOKENS: 100, A.USAGE_OUTPUT_TOKENS: 20,
        A.RESPONSE_FINISH_REASONS: ["stop"], A.RESPONSE_ID: "chatcmpl-1",
        A.CONVERSATION_ID: "c-1",
    }
    attrs.update(overrides)
    return Span(trace_id="t", span_id="1", parent_span_id="", name="chat gpt-4o",
                kind=SpanKind.CLIENT, start_ns=1, end_ns=2, attributes=attrs)


class TestAttributes(unittest.TestCase):
    def test_operations_set(self):
        self.assertIn("invoke_agent", OPERATIONS)
        self.assertIn("execute_tool", OPERATIONS)
        self.assertIn("invoke_workflow", OPERATIONS)

    def test_is_agent_operation(self):
        self.assertTrue(is_agent_operation("invoke_agent"))
        self.assertTrue(is_agent_operation("create_agent"))
        self.assertFalse(is_agent_operation("chat"))

    def test_is_model_operation(self):
        self.assertTrue(is_model_operation("chat"))
        self.assertTrue(is_model_operation("embeddings"))
        self.assertFalse(is_model_operation("execute_tool"))

    def test_operation_of_empty_when_missing(self):
        self.assertEqual(operation_of(Span("t", "1")), "")

    def test_deprecated_table(self):
        self.assertEqual(DEPRECATED_KEYS["gen_ai.system"], "gen_ai.provider.name")
        self.assertIn("cache_write", DEPRECATED_KEYS[
            "gen_ai.usage.cache_creation.input_tokens"])

    def test_span_name_helpers(self):
        self.assertEqual(span_name_for("chat", {A.REQUEST_MODEL: "gpt-4o"}),
                         "chat gpt-4o")
        self.assertEqual(span_name_for("execute_tool", {A.TOOL_NAME: "search"}),
                         "execute_tool search")
        self.assertEqual(span_name_for("invoke_agent", {A.AGENT_NAME: "planner"}),
                         "invoke_agent planner")
        self.assertEqual(span_name_for("invoke_workflow", {A.WORKFLOW_NAME: "wf"}),
                         "invoke_workflow wf")

    def test_span_name_fallback_when_missing_attr(self):
        self.assertEqual(_snf("chat", {}), "chat unknown-model")
        self.assertEqual(_snf("unknown_op", {}), "unknown_op")


class TestRequirements(unittest.TestCase):
    def test_unknown_operation_falls_back(self):
        req = requirements_for("nope")
        self.assertEqual(req.required, (A.OPERATION_NAME,))
        self.assertEqual(req.recommended, ())

    def test_empty_operation_falls_back(self):
        self.assertEqual(requirements_for(""), requirements_for("nope"))

    def test_chat_required(self):
        req = requirements_for("chat")
        self.assertIn(A.OPERATION_NAME, req.required)
        self.assertIn(A.PROVIDER_NAME, req.required)
        self.assertIn(A.REQUEST_MODEL, req.required)

    def test_execute_tool_required(self):
        req = requirements_for("execute_tool")
        self.assertEqual(set(req.required), {A.OPERATION_NAME, A.TOOL_NAME})

    def test_invoke_agent_suggested_internal(self):
        self.assertEqual(requirements_for("invoke_agent").suggested_kind, "internal")

    def test_chat_suggested_client(self):
        self.assertEqual(requirements_for("chat").suggested_kind, "client")

    def test_missing_required(self):
        req = requirements_for("chat")
        self.assertEqual(len(req.missing_required({A.OPERATION_NAME: "chat"})), 2)

    def test_missing_recommended(self):
        req = requirements_for("chat")
        missing = req.missing_recommended({A.OPERATION_NAME: "chat"})
        self.assertIn(A.RESPONSE_ID, missing)

    def test_empty_string_counts_as_missing(self):
        req = requirements_for("chat")
        self.assertIn(A.PROVIDER_NAME,
                      req.missing_required({A.OPERATION_NAME: "chat",
                                            A.PROVIDER_NAME: "  "}))

    def test_empty_list_counts_as_missing(self):
        req = requirements_for("chat")
        self.assertIn(A.RESPONSE_FINISH_REASONS,
                      req.missing_recommended({A.RESPONSE_FINISH_REASONS: []}))


class TestGrading(unittest.TestCase):
    def test_full_chat_is_a(self):
        g = grade_span(chat_span())
        self.assertEqual(g.grade, "A")
        self.assertTrue(g.passed)

    def test_missing_required_fails(self):
        g = grade_span(Span("t", "1", "", "", SpanKind.CLIENT, 1, 2,
                            attributes={A.OPERATION_NAME: "chat"}))
        self.assertFalse(g.passed)
        self.assertIn("D", g.grade)

    def test_unknown_operation_grades_low(self):
        g = grade_span(Span("t", "1", "", "x", SpanKind.INTERNAL, 1, 2))
        self.assertLess(g.score, 100)

    def test_recommended_missing_is_b(self):
        span = chat_span()
        span.attributes.pop(A.USAGE_INPUT_TOKENS)
        span.attributes.pop(A.USAGE_OUTPUT_TOKENS)
        g = grade_span(span)
        self.assertTrue(g.passed)          # 只是 Recommended，没失败
        self.assertLess(g.score, 100)

    def test_deprecated_key_penalized(self):
        span = chat_span()
        span.attributes["gen_ai.system"] = "openai"
        g = grade_span(span)
        self.assertTrue(any(f.kind == "deprecated-key" for f in g.findings))

    def test_bad_span_name_penalized(self):
        span = chat_span()
        span.name = "totally-wrong"
        g = grade_span(span)
        self.assertTrue(any(f.kind == "span-name" for f in g.findings))

    def test_name_with_suffix_still_ok(self):
        span = chat_span()
        span.name = "chat gpt-4o extra-suffix"
        g = grade_span(span)
        self.assertFalse(any(f.kind == "span-name" for f in g.findings))

    def test_bad_kind_penalized(self):
        span = chat_span()
        span.kind = SpanKind.INTERNAL
        g = grade_span(span)
        self.assertTrue(any(f.kind == "span-kind" for f in g.findings))

    def test_skip_name_check(self):
        span = chat_span()
        span.name = "whatever"
        span.kind = SpanKind.INTERNAL
        g = grade_span(span, skip_name_check=True)
        self.assertFalse(any(f.kind in ("span-name", "span-kind") for f in g.findings))

    def test_score_never_negative(self):
        blank = Span("t", "1", "", "", SpanKind.INTERNAL, 1, 2,
                     attributes={A.OPERATION_NAME: "invoke_workflow"})
        self.assertGreaterEqual(grade_span(blank).score, 0)

    def test_grade_spans_report_shape(self):
        report = grade_spans([chat_span(), chat_span()])
        self.assertEqual(report["total"], 2)
        self.assertEqual(report["grade"], "A")
        self.assertIn("chat", report["by_operation"])

    def test_grade_spans_empty(self):
        report = grade_spans([])
        self.assertEqual(report["total"], 0)
        self.assertEqual(report["grade"], "A")

    def test_summarize_line(self):
        text = summarize(grade_spans([chat_span()]))
        self.assertIn("A", text)
        self.assertIn("1 条", text)

    def test_summarize_empty(self):
        self.assertIn("没有", summarize(grade_spans([])))

    def test_to_dict_serializable(self):
        self.assertIn("score", grade_span(chat_span()).to_dict())


if __name__ == "__main__":
    unittest.main()
