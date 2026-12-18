from __future__ import annotations

import unittest

from agentlens.contract import (
    Span, SpanKind, StatusCode, TraceContext, canonical_json, content_hash,
    format_traceparent, make_trace, new_span_id, new_trace_id, parse_meta,
    parse_traceparent,
)
from agentlens.contract.errors import TraceContextError
from agentlens.contract.trace_context import clamp_tracestate

TID = "0af7651916cd43dd8448eb211c80319c"
SID = "b7ad6b7169203331"


class TestTraceparent(unittest.TestCase):
    def test_format_and_parse_roundtrip(self):
        tp = format_traceparent(TID, SID, 1)
        self.assertEqual(tp, "00-%s-%s-01" % (TID, SID))
        self.assertEqual(parse_traceparent(tp), (TID, SID, 1))

    def test_parse_rejects_empty(self):
        with self.assertRaises(TraceContextError):
            parse_traceparent("")

    def test_parse_rejects_wrong_segment_count(self):
        with self.assertRaises(TraceContextError):
            parse_traceparent("00-" + TID + "-" + SID)

    def test_parse_rejects_all_zero_trace_id(self):
        with self.assertRaises(TraceContextError):
            parse_traceparent("00-" + "0" * 32 + "-" + SID + "-01")

    def test_parse_rejects_all_zero_parent_id(self):
        with self.assertRaises(TraceContextError):
            parse_traceparent("00-" + TID + "-" + "0" * 16 + "-01")

    def test_parse_rejects_ff_version(self):
        with self.assertRaises(TraceContextError):
            parse_traceparent("ff-" + TID + "-" + SID + "-01")

    def test_parse_rejects_uppercase_hex(self):
        with self.assertRaises(TraceContextError):
            parse_traceparent("00-" + TID.upper() + "-" + SID + "-01")

    def test_parse_rejects_bad_flags(self):
        with self.assertRaises(TraceContextError):
            parse_traceparent("00-" + TID + "-" + SID + "-0g")

    def test_version_00_requires_exactly_four_parts(self):
        with self.assertRaises(TraceContextError):
            parse_traceparent("00-" + TID + "-" + SID + "-01-extra")

    def test_version_01_tolerates_extra_parts(self):
        tid, sid, flags = parse_traceparent("01-%s-%s-01-extra" % (TID, SID))
        self.assertEqual((tid, sid, flags), (TID, SID, 1))

    def test_format_rejects_bad_ids(self):
        with self.assertRaises(TraceContextError):
            format_traceparent("short", SID)
        with self.assertRaises(TraceContextError):
            format_traceparent(TID, "0" * 16)
        with self.assertRaises(TraceContextError):
            format_traceparent(TID, SID, 256)


class TestTraceContext(unittest.TestCase):
    def test_new_ids_have_right_length(self):
        self.assertEqual(len(new_trace_id()), 32)
        self.assertEqual(len(new_span_id()), 16)
        int(new_trace_id(), 16)
        int(new_span_id(), 16)

    def test_child_keeps_trace_and_new_span(self):
        ctx = TraceContext(TID, SID, 1)
        child = ctx.with_span()
        self.assertEqual(child.trace_id, TID)
        self.assertNotEqual(child.span_id, SID)
        self.assertEqual(child.flags, 1)

    def test_sampled_flag(self):
        self.assertTrue(TraceContext(TID, SID, 1).sampled)
        self.assertFalse(TraceContext(TID, SID, 0).sampled)

    def test_meta_roundtrip(self):
        ctx = TraceContext(TID, SID, 1, "vendor=1")
        got = parse_meta(ctx.to_meta())
        self.assertIsNotNone(got)
        self.assertEqual(got.trace_id, TID)
        self.assertEqual(got.tracestate, "vendor=1")

    def test_parse_meta_without_traceparent_returns_none(self):
        self.assertIsNone(parse_meta({}))
        self.assertIsNone(parse_meta(None))

    def test_parse_meta_propagates_error(self):
        with self.assertRaises(TraceContextError):
            parse_meta({"traceparent": "bogus"})

    def test_tracestate_clamped_to_limit(self):
        raw = ",".join("k%d=v%d" % (i, i) for i in range(120))
        out = clamp_tracestate(raw, 512)
        self.assertLessEqual(len(out), 512)
        self.assertTrue(out)

    def test_tracestate_untouched_when_short(self):
        self.assertEqual(clamp_tracestate("a=1,b=2"), "a=1,b=2")


class TestModel(unittest.TestCase):
    def test_span_duration(self):
        span = Span("t", "1", start_ns=1000, end_ns=2000)
        self.assertEqual(span.duration_ns, 1000)
        self.assertEqual(span.duration_ms, 0.001)

    def test_negative_duration_clamped(self):
        span = Span("t", "1", start_ns=2000, end_ns=1000)
        self.assertEqual(span.duration_ns, 0)

    def test_operation_reads_attribute(self):
        span = Span("t", "1", attributes={"gen_ai.operation.name": "chat"})
        self.assertEqual(span.operation, "chat")

    def test_failed_by_status_or_error_type(self):
        s1 = Span("t", "1", status_code=StatusCode.ERROR)
        s2 = Span("t", "2", attributes={"error.type": "timeout"})
        s3 = Span("t", "3")
        self.assertTrue(s1.failed)
        self.assertTrue(s2.failed)
        self.assertFalse(s3.failed)

    def test_kind_from_otlp_int(self):
        self.assertIs(SpanKind.from_otlp(3), SpanKind.CLIENT)
        self.assertIs(SpanKind.from_otlp("server"), SpanKind.SERVER)
        self.assertIs(SpanKind.from_otlp("nonsense"), SpanKind.UNSPECIFIED)

    def test_kind_to_otlp_vocab(self):
        self.assertEqual(SpanKind.CLIENT.to_otlp(), 3)
        self.assertEqual(SpanKind.INTERNAL.to_otlp(), 1)

    def test_status_from_otlp_int(self):
        self.assertIs(StatusCode.from_otlp(2), StatusCode.ERROR)
        self.assertIs(StatusCode.from_otlp("ok"), StatusCode.OK)

    def test_span_dict_roundtrip(self):
        span = Span(trace_id="t", span_id="1", parent_span_id="p", name="n",
                    kind=SpanKind.CLIENT, start_ns=1, end_ns=2,
                    status_code=StatusCode.OK, attributes={"a": 1},
                    events=[{"name": "e"}], resource={"service.name": "s"},
                    scope="sc")
        again = Span.from_dict(span.to_dict())
        self.assertEqual(again.to_dict(), span.to_dict())

    def test_from_dict_minimal(self):
        span = Span.from_dict({"traceId": "t", "spanId": "1"})
        self.assertEqual(span.name, "")
        self.assertIs(span.kind, SpanKind.INTERNAL)

    def test_span_service_property(self):
        span = Span("t", "1", resource={"service.name": "svc"})
        self.assertEqual(span.service, "svc")


class TestTrace(unittest.TestCase):
    def _tree(self):
        return make_trace("t", [
            Span("t", "root", "", "root", SpanKind.INTERNAL, 0, 100),
            Span("t", "a", "root", "a", SpanKind.CLIENT, 10, 50),
            Span("t", "b", "a", "b", SpanKind.INTERNAL, 20, 30),
            Span("t", "orphan", "missing", "orphan", SpanKind.INTERNAL, 5, 6),
        ])

    def test_roots_and_orphans(self):
        trace = self._tree()
        self.assertEqual([s.span_id for s in trace.roots], ["root"])
        self.assertEqual(trace.orphans, ["orphan"])

    def test_duration_and_root(self):
        trace = self._tree()
        self.assertEqual(trace.duration_ms, 0.0001)
        self.assertEqual(trace.root.span_id, "root")

    def test_descendants_are_recursive(self):
        trace = self._tree()
        ids = sorted(s.span_id for s in trace.descendants("root"))
        self.assertEqual(ids, ["a", "b"])

    def test_children_map(self):
        trace = self._tree()
        self.assertEqual(trace.children["root"], ["a"])
        self.assertEqual(trace.children["a"], ["b"])

    def test_services_sorted_unique(self):
        trace = make_trace("t", [
            Span("t", "1", "", resource={"service.name": "b"}),
            Span("t", "2", "", resource={"service.name": "a"}),
            Span("t", "3", "", resource={"service.name": "a"}),
        ])
        self.assertEqual(trace.services, ["a", "b"])

    def test_ascii_tree_contains_names(self):
        tree = self._tree().ascii_tree()
        self.assertIn("root", tree)
        self.assertIn("b", tree)

    def test_empty_trace_does_not_crash(self):
        trace = make_trace("t", [])
        self.assertIsNone(trace.root)
        self.assertEqual(trace.duration_ms, 0.0)
        self.assertEqual(trace.ascii_tree(), "(empty trace)")

    def test_multiple_roots_pick_earliest(self):
        trace = make_trace("t", [
            Span("t", "late", "", "late", SpanKind.INTERNAL, 50, 60),
            Span("t", "early", "", "early", SpanKind.INTERNAL, 10, 20),
        ])
        self.assertEqual(trace.root.span_id, "early")


class TestCanonical(unittest.TestCase):
    def test_key_order_does_not_matter(self):
        self.assertEqual(canonical_json({"b": 1, "a": 2}),
                         canonical_json({"a": 2, "b": 1}))

    def test_hash_is_stable(self):
        self.assertEqual(content_hash({"a": 1}), content_hash({"a": 1}))

    def test_hash_differs_on_different_content(self):
        self.assertNotEqual(content_hash({"a": 1}), content_hash({"a": 2}))

    def test_unicode_kept_readable(self):
        self.assertIn("中文", canonical_json({"k": "中文"}))

    def test_nested_structure_is_sorted(self):
        self.assertEqual(canonical_json({"z": {"b": 1, "a": 2}}),
                         '{"z":{"a":2,"b":1}}')


if __name__ == "__main__":
    unittest.main()
