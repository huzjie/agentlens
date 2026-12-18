from __future__ import annotations

import unittest

from agentlens.analytics.anomalies import (
    anomalies_report, detect_anomalies, error_breakdown, no_progress_loop,
    retry_storms, slow_spans, tool_error_clusters,
)
from agentlens.analytics.attribution import attribute
from agentlens.analytics.baseline import Baseline, learn_baseline, score_against_baseline
from agentlens.analytics.cost import (
    DEFAULT_PRICES, cache_savings, compute_cost, load_prices, price_table,
    span_cost, trace_cost, usage_of,
)
from agentlens.analytics.latency import (
    latency_by_operation, longest_first, percentile, self_time_ms,
    summarize_latency,
)
from agentlens.analytics.report import generate_report_card
from agentlens.contract.model import Span, SpanKind, StatusCode, make_trace
from agentlens.semconv.attributes import A


def trace_fixture():
    spans = [
        Span(trace_id="t", span_id="root", parent_span_id="",
             name="invoke_agent demo", kind=SpanKind.INTERNAL,
             start_ns=0, end_ns=10_000_000, status_code=StatusCode.OK,
             attributes={A.OPERATION_NAME: "invoke_agent", A.AGENT_NAME: "demo"}),
        Span(trace_id="t", span_id="c1", parent_span_id="root",
             name="chat gpt-4o", kind=SpanKind.CLIENT,
             start_ns=1_000_000, end_ns=4_000_000, status_code=StatusCode.OK,
             attributes={A.OPERATION_NAME: "chat", A.PROVIDER_NAME: "openai",
                         A.REQUEST_MODEL: "gpt-4o", A.RESPONSE_MODEL: "gpt-4o",
                         A.USAGE_INPUT_TOKENS: 1_000_000,
                         A.USAGE_OUTPUT_TOKENS: 1_000_000,
                         A.USAGE_CACHE_READ: 200_000}),
        Span(trace_id="t", span_id="t1", parent_span_id="root",
             name="execute_tool search", kind=SpanKind.INTERNAL,
             start_ns=4_000_000, end_ns=6_000_000, status_code=StatusCode.ERROR,
             attributes={A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "search",
                         A.ERROR_TYPE: "tool_error"}),
        Span(trace_id="t", span_id="t2", parent_span_id="t1",
             name="execute_tool sub", kind=SpanKind.INTERNAL,
             start_ns=4_500_000, end_ns=5_000_000, status_code=StatusCode.OK,
             attributes={A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "sub"}),
    ]
    return make_trace("t", spans), spans


class TestCost(unittest.TestCase):
    def test_price_table_is_copy(self):
        table = price_table()
        table["gpt-4o"]["input"] = 99
        self.assertNotEqual(DEFAULT_PRICES["gpt-4o"]["input"], 99)

    def test_known_model_exact(self):
        cost, notes = compute_cost({"input": 1_000_000, "output": 0}, "gpt-4o")
        self.assertAlmostEqual(cost, 2.5)
        self.assertEqual(notes, [])

    def test_cache_read_discount(self):
        cost, _ = compute_cost({"input": 1_000_000, "output": 0,
                                "cache_read": 1_000_000}, "gpt-4o")
        self.assertAlmostEqual(cost, 1.25)

    def test_cache_write_charged(self):
        cost, _ = compute_cost({"input": 1_000_000, "output": 0,
                                "cache_write": 1_000_000}, "claude-sonnet-4")
        self.assertAlmostEqual(cost, 3.75)

    def test_input_excludes_cache_mode(self):
        cost, _ = compute_cost({"input": 1_000_000, "output": 0,
                                "cache_read": 1_000_000}, "gpt-4o",
                               input_includes_cache=False)
        self.assertAlmostEqual(cost, 2.5 + 1.25)

    def test_unknown_model_returns_none(self):
        cost, notes = compute_cost({"input": 1}, "nope-model")
        self.assertIsNone(cost)
        self.assertTrue(notes)

    def test_prefix_match_by_model_version(self):
        cost, _ = compute_cost({"input": 1_000_000}, "gpt-4o-2024-08-06")
        self.assertAlmostEqual(cost, 2.5)

    def test_cache_over_input_clamped(self):
        cost, notes = compute_cost({"input": 100, "output": 0,
                                    "cache_read": 1000}, "gpt-4o")
        self.assertIsNotNone(cost)
        self.assertTrue(notes)

    def test_usage_of_handles_both_write_keys(self):
        self.assertEqual(usage_of({A.USAGE_CACHE_WRITE_V01: 5})["cache_write"], 5.0)
        self.assertEqual(usage_of({A.USAGE_CACHE_WRITE: 5})["cache_write"], 5.0)

    def test_usage_of_non_numeric(self):
        self.assertEqual(usage_of({A.USAGE_INPUT_TOKENS: "abc"})["input"], 0.0)

    def test_span_cost_non_model_span_is_zero(self):
        span = Span("t", "1", attributes={A.OPERATION_NAME: "execute_tool"})
        cost, notes = span_cost(span)
        self.assertEqual(cost, 0.0)
        self.assertEqual(notes, [])

    def test_span_cost_without_usage_warns(self):
        span = Span("t", "1", attributes={A.OPERATION_NAME: "chat",
                                          A.REQUEST_MODEL: "gpt-4o"})
        cost, notes = span_cost(span)
        self.assertEqual(cost, 0.0)
        self.assertTrue(notes)

    def test_trace_cost_sums(self):
        trace, _ = trace_fixture()
        result = trace_cost(trace)
        self.assertAlmostEqual(result["total"], 12.25)
        self.assertEqual(result["calls"], 1)

    def test_trace_cost_unknown_model_noted(self):
        trace = make_trace("t", [
            Span(trace_id="t", span_id="1", parent_span_id="", name="chat mystery-1",
                 kind=SpanKind.CLIENT, start_ns=1, end_ns=2, status_code=StatusCode.OK,
                 attributes={A.OPERATION_NAME: "chat",
                             A.REQUEST_MODEL: "mystery-1",
                             A.USAGE_INPUT_TOKENS: 10}),
        ])
        result = trace_cost(trace)
        self.assertEqual(result["total"], 0.0)
        self.assertTrue(any("未知模型" in n for n in result["notes"]))

    def test_cache_savings(self):
        actual, full = cache_savings(
            {"input": 1_000_000, "output": 0, "cache_read": 500_000}, "gpt-4o")
        self.assertAlmostEqual(full, 2.5)
        self.assertAlmostEqual(actual, 0.5 * 2.5 + 0.5 * 1.25)

    def test_cache_savings_unknown_model(self):
        self.assertEqual(cache_savings({"input": 1}, "nope"), (0.0, 0.0))

    def test_load_prices_missing_file(self):
        self.assertEqual(load_prices("/no/such/path.json"),
                         price_table())


class TestLatency(unittest.TestCase):
    def test_percentile_nearest_rank(self):
        self.assertEqual(percentile([1, 2, 3, 4], 50), 2)
        self.assertEqual(percentile([1, 2, 3, 4], 100), 4)
        self.assertEqual(percentile([1, 2, 3, 4], 0), 1)

    def test_percentile_empty(self):
        self.assertEqual(percentile([], 95), 0.0)

    def test_percentile_single(self):
        self.assertEqual(percentile([7], 95), 7)

    def test_summarize_latency_shape(self):
        s = summarize_latency([10, 20, 30])
        self.assertEqual(s["count"], 3)
        self.assertEqual(s["mean"], 20)
        self.assertEqual(s["max"], 30)

    def test_summarize_empty(self):
        s = summarize_latency([])
        self.assertEqual(s["count"], 0)
        self.assertEqual(s["p95"], 0.0)

    def test_longest_first(self):
        trace, spans = trace_fixture()
        out = longest_first(spans, limit=2)
        self.assertEqual(len(out), 2)
        self.assertEqual(out[0]["duration_ms"], 10.0)

    def test_latency_by_operation(self):
        trace, spans = trace_fixture()
        by_op = latency_by_operation(spans)
        self.assertIn("chat", by_op)
        self.assertEqual(by_op["chat"]["count"], 1)

    def test_self_time_does_not_double_subtract(self):
        trace, spans = trace_fixture()
        by_id = {s.span_id: s for s in spans}
        self.assertAlmostEqual(self_time_ms(by_id["root"], trace), 5.0)

    def test_self_time_clamped_non_negative(self):
        spans = [Span("t", "p", "", "", SpanKind.INTERNAL, 0, 1),
                 Span("t", "c", "p", "", SpanKind.INTERNAL, 0, 5)]
        trace = make_trace("t", spans)
        self.assertGreaterEqual(self_time_ms(spans[0], trace), 0.0)


class TestAttribution(unittest.TestCase):
    def test_headline_and_bottlenecks(self):
        trace, _ = trace_fixture()
        report = attribute(trace)
        self.assertEqual(report["bottlenecks"][0]["span_id"], "root")
        self.assertTrue(report["headline"])
        self.assertGreater(report["cost_usd"], 0)

    def test_cost_by_operation(self):
        trace, _ = trace_fixture()
        report = attribute(trace)
        self.assertIn("chat", report["cost_by_operation"])

    def test_empty_trace(self):
        trace = make_trace("t", [])
        report = attribute(trace)
        self.assertEqual(report["bottlenecks"], [])
        self.assertEqual(report["cost_usd"], 0.0)


class TestAnomalies(unittest.TestCase):
    def test_retry_storm_threshold(self):
        trace = make_trace("t", [
            Span("t", "s%d" % i, "", "execute_tool q", SpanKind.INTERNAL,
                 i, i + 1, attributes={A.OPERATION_NAME: "execute_tool",
                                       A.TOOL_NAME: "q"})
            for i in range(4)])
        storms = retry_storms(trace, threshold=3)
        self.assertEqual(storms[0]["count"], 4)

    def test_no_storm_below_threshold(self):
        trace = make_trace("t", [
            Span("t", "s1", "", "execute_tool q",
                 attributes={A.OPERATION_NAME: "execute_tool", A.TOOL_NAME: "q"})])
        self.assertEqual(retry_storms(trace, threshold=3), [])

    def test_tool_error_clusters(self):
        _, spans = trace_fixture()
        clusters = tool_error_clusters(spans)
        top = clusters[0]
        self.assertEqual(top["tool"], "search")
        self.assertEqual(top["failures"], 1)
        self.assertEqual(top["error_types"], {"tool_error": 1})

    def test_slow_spans_filter(self):
        _, spans = trace_fixture()
        out = slow_spans(spans, min_ms=9.0)
        self.assertEqual(out[0]["span"], "invoke_agent demo")

    def test_error_breakdown(self):
        _, spans = trace_fixture()
        report = error_breakdown(spans)
        self.assertEqual(report["failed_spans"], 1)
        self.assertIn("tool_error", report["by_error_type"])

    def test_no_progress_loop_detected(self):
        spans = [Span("t", "s%d" % i, "", "execute_tool same",
                      SpanKind.INTERNAL, i, i + 1,
                      attributes={A.OPERATION_NAME: "execute_tool",
                                  A.TOOL_NAME: "same",
                                  A.TOOL_CALL_ARGUMENTS: {"q": "x"}})
                 for i in range(6)]
        self.assertTrue(no_progress_loop(make_trace("t", spans))["suspected"])

    def test_no_progress_loop_not_triggered_by_distinct_args(self):
        spans = [Span("t", "s%d" % i, "", "execute_tool same",
                      SpanKind.INTERNAL, i, i + 1,
                      attributes={A.OPERATION_NAME: "execute_tool",
                                  A.TOOL_NAME: "same",
                                  A.TOOL_CALL_ARGUMENTS: {"q": i}})
                 for i in range(6)]
        self.assertFalse(no_progress_loop(make_trace("t", spans))["suspected"])

    def test_detect_anomalies_list(self):
        _, spans = trace_fixture()
        out = detect_anomalies(spans)
        self.assertIsInstance(out, list)

    def test_anomalies_report_shape(self):
        _, spans = trace_fixture()
        report = anomalies_report(spans)
        self.assertIn("anomalies", report)
        self.assertIn("errors", report)
        self.assertIn("slow", report)


class TestBaseline(unittest.TestCase):
    def test_learn_baseline(self):
        trace, _ = trace_fixture()
        base = learn_baseline([trace])
        self.assertEqual(base.sample_traces, 1)
        self.assertEqual(base.sample_spans, 4)
        self.assertGreater(base.cost_per_trace_usd["median"], 0)

    def test_baseline_roundtrip(self):
        trace, _ = trace_fixture()
        base = learn_baseline([trace])
        self.assertEqual(Baseline(**base.to_dict()).to_dict(), base.to_dict())

    def test_slow_span_is_flagged(self):
        trace, _ = trace_fixture()
        base = learn_baseline([trace])
        slow = make_trace("t", [
            Span("t", "1", "", "chat gpt-4o", SpanKind.CLIENT,
                 0, 300_000_000, status_code=StatusCode.OK,
                 attributes={A.OPERATION_NAME: "chat",
                             A.REQUEST_MODEL: "gpt-4o"})])
        score = score_against_baseline(slow, base)
        self.assertTrue(any(d["kind"] == "latency" for d in score["deviations"]))

    def test_cost_spike_flagged(self):
        trace, _ = trace_fixture()
        base = learn_baseline([make_trace("x", [])])
        base.cost_per_trace_usd = {"median": 0.01, "p95": 0.01,
                                   "alert_at": 0.03, "samples": 1}
        score = score_against_baseline(trace, base)
        self.assertTrue(any(d["kind"] == "cost" for d in score["deviations"]))

    def test_empty_traces_baseline(self):
        base = learn_baseline([])
        self.assertEqual(base.sample_traces, 0)
        self.assertEqual(base.error_rate, 0.0)


class TestReport(unittest.TestCase):
    def test_report_contains_sections(self):
        trace, _ = trace_fixture()
        card = generate_report_card(trace)
        self.assertTrue(card.startswith("## agentlens 报告卡"))
        self.assertIn("### 瓶颈归因", card)
        self.assertIn("### 延迟分位", card)
        self.assertIn("### 异常", card)

    def test_report_on_clean_trace_has_no_anomaly_section(self):
        trace = make_trace("t", [
            Span("t", "1", "", "chat gpt-4o", SpanKind.CLIENT, 0, 1000,
                 status_code=StatusCode.OK,
                 attributes={A.OPERATION_NAME: "chat",
                             A.PROVIDER_NAME: "openai",
                             A.REQUEST_MODEL: "gpt-4o"})])
        card = generate_report_card(trace)
        self.assertNotIn("### 异常", card)

    def test_report_includes_cost(self):
        trace, _ = trace_fixture()
        card = generate_report_card(trace)
        self.assertIn("成本", card)


if __name__ == "__main__":
    unittest.main()
