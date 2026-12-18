from __future__ import annotations

import json
import unittest

from agentlens.collector.errors import DecodeError
from agentlens.collector.jsonl import read_jsonl, write_jsonl
from agentlens.collector.otlp import (
    anyvalue_to_python, attributes_to_dict, decode_payload, decode_span,
    encode_payload, encode_span, python_to_anyvalue,
)
from agentlens.contract.model import Span, SpanKind, StatusCode

TID = "0af7651916cd43dd8448eb211c80319c"
SID = "b7ad6b7169203331"


def payload(**overrides):
    span = {
        "traceId": TID, "spanId": SID, "parentSpanId": "", "name": "chat gpt-4o",
        "kind": 3, "startTimeUnixNano": "1000", "endTimeUnixNano": "5000",
        "status": {"code": 1},
        "attributes": [
            {"key": "gen_ai.operation.name", "value": {"stringValue": "chat"}},
            {"key": "gen_ai.usage.input_tokens", "value": {"intValue": "128"}},
            {"key": "gen_ai.request.temperature", "value": {"doubleValue": 0.2}},
            {"key": "gen_ai.request.stream", "value": {"boolValue": True}},
        ],
        "events": [{"timeUnixNano": "2000", "name": "evt",
                    "attributes": [{"key": "n", "value": {"intValue": "1"}}]}],
    }
    span.update(overrides)
    return {"resourceSpans": [{
        "resource": {"attributes": [
            {"key": "service.name", "value": {"stringValue": "agent"}}]},
        "scopeSpans": [{
            "scope": {"name": "test", "version": "0.1"},
            "spans": [span],
        }],
    }]}


class TestAnyValue(unittest.TestCase):
    def test_string(self):
        self.assertEqual(anyvalue_to_python({"stringValue": "x"}), "x")

    def test_int_string(self):
        self.assertEqual(anyvalue_to_python({"intValue": "42"}), 42)

    def test_double(self):
        self.assertEqual(anyvalue_to_python({"doubleValue": 0.5}), 0.5)

    def test_bool(self):
        self.assertIs(anyvalue_to_python({"boolValue": True}), True)

    def test_array(self):
        self.assertEqual(anyvalue_to_python(
            {"arrayValue": {"values": [{"stringValue": "a"},
                                       {"intValue": "1"}]}}), ["a", 1])

    def test_kvlist(self):
        self.assertEqual(anyvalue_to_python(
            {"kvlistValue": {"values": [
                {"key": "k", "value": {"stringValue": "v"}}]}}), {"k": "v"})

    def test_unknown_field_is_none(self):
        self.assertIsNone(anyvalue_to_python({}))

    def test_roundtrip_all_scalars(self):
        for value in ["s", 42, 0.5, True, ["a", 1], {"k": "v"}]:
            self.assertEqual(anyvalue_to_python(python_to_anyvalue(value)), value)

    def test_none_becomes_empty_string(self):
        self.assertEqual(python_to_anyvalue(None), {"stringValue": ""})


class TestDecode(unittest.TestCase):
    def test_decode_basic(self):
        spans = decode_payload(payload())
        self.assertEqual(len(spans), 1)
        span = spans[0]
        self.assertEqual(span.trace_id, TID)
        self.assertEqual(span.span_id, SID)
        self.assertEqual(span.start_ns, 1000)
        self.assertEqual(span.end_ns, 5000)
        self.assertIs(span.kind, SpanKind.CLIENT)
        self.assertIs(span.status_code, StatusCode.OK)

    def test_decode_attributes_types(self):
        attrs = decode_payload(payload())[0].attributes
        self.assertEqual(attrs["gen_ai.usage.input_tokens"], 128)
        self.assertEqual(attrs["gen_ai.request.temperature"], 0.2)
        self.assertIs(attrs["gen_ai.request.stream"], True)

    def test_decode_resource_and_scope(self):
        span = decode_payload(payload())[0]
        self.assertEqual(span.service, "agent")
        self.assertEqual(span.scope, "test")

    def test_decode_events(self):
        span = decode_payload(payload())[0]
        self.assertEqual(len(span.events), 1)
        self.assertEqual(span.events[0]["name"], "evt")
        self.assertEqual(span.events[0]["attributes"]["n"], 1)

    def test_decode_status_message(self):
        span = decode_payload(payload(status={"code": 2, "message": "boom"}))[0]
        self.assertIs(span.status_code, StatusCode.ERROR)
        self.assertEqual(span.status_message, "boom")

    def test_decode_numeric_timestamps(self):
        span = decode_payload(payload(startTimeUnixNano=10,
                                      endTimeUnixNano=20))[0]
        self.assertEqual(span.start_ns, 10)

    def test_decode_flat_array(self):
        spans = decode_payload([{"traceId": "a" * 32, "spanId": "b" * 16,
                                 "name": "x", "kind": 1}])
        self.assertEqual(spans[0].name, "x")

    def test_decode_single_flat_object(self):
        spans = decode_payload({"traceId": "a" * 32, "spanId": "b" * 16,
                                "name": "x"})
        self.assertEqual(spans[0].name, "x")

    def test_decode_rejects_garbage(self):
        with self.assertRaises(DecodeError):
            decode_payload({"not": "a payload"})

    def test_decode_rejects_non_dict(self):
        with self.assertRaises(DecodeError):
            decode_payload("nope")   # type: ignore[arg-type]

    def test_decode_legacy_instrumentation_library_spans(self):
        data = {"resourceSpans": [{
            "instrumentationLibrarySpans": [{
                "instrumentationLibrary": {"name": "old"},
                "spans": [{"traceId": "a" * 32, "spanId": "b" * 16}],
            }],
        }]}
        spans = decode_payload(data)
        self.assertEqual(spans[0].scope, "old")

    def test_attributes_dict_input_tolerated(self):
        self.assertEqual(attributes_to_dict({"x": 1}), {"x": 1})

    def test_attributes_list_ignores_malformed(self):
        self.assertEqual(attributes_to_dict([{"noKey": 1}]), {})

    def test_decode_span_without_parent(self):
        span = decode_span({"traceId": TID, "spanId": SID}, {})
        self.assertEqual(span.parent_span_id, "")


class TestEncode(unittest.TestCase):
    def test_encode_then_decode_roundtrip(self):
        span = decode_payload(payload())[0]
        again = decode_payload(encode_payload([span]))[0]
        for field in ("trace_id", "span_id", "parent_span_id", "name", "kind",
                      "start_ns", "end_ns", "status_code", "attributes",
                      "service", "scope"):
            self.assertEqual(getattr(span, field), getattr(again, field), field)

    def test_encode_uses_span_scope(self):
        span = Span(trace_id=TID, span_id=SID, scope="my-scope")
        out = encode_payload([span])
        self.assertEqual(
            out["resourceSpans"][0]["scopeSpans"][0]["scope"]["name"], "my-scope")

    def test_encode_default_scope(self):
        span = Span(trace_id=TID, span_id=SID)
        out = encode_payload([span])
        self.assertEqual(
            out["resourceSpans"][0]["scopeSpans"][0]["scope"]["name"], "agentlens")

    def test_encode_kind_as_int_and_ns_as_str(self):
        span = Span(trace_id=TID, span_id=SID, kind=SpanKind.CLIENT,
                    start_ns=1, end_ns=2)
        encoded = encode_span(span)
        self.assertEqual(encoded["kind"], 3)
        self.assertEqual(encoded["startTimeUnixNano"], "1")

    def test_encode_groups_by_resource(self):
        a = Span(trace_id=TID, span_id=SID, resource={"service.name": "a"})
        b = Span(trace_id=TID, span_id="c" * 16, resource={"service.name": "b"})
        out = encode_payload([a, b])
        self.assertEqual(len(out["resourceSpans"]), 2)

    def test_encode_empty(self):
        self.assertEqual(encode_payload([]), {"resourceSpans": []})

    def test_encoded_json_is_serializable(self):
        span = Span(trace_id=TID, span_id=SID, attributes={"a": [1, {"b": True}]})
        json.dumps(encode_payload([span]))


class TestJsonl(unittest.TestCase):
    def test_read_strips_bom(self):
        records, bad = read_jsonl('\ufeff{"a":1}\n')
        self.assertEqual(records, [{"a": 1}])
        self.assertEqual(bad, [])

    def test_bad_line_skipped(self):
        records, bad = read_jsonl('{"a":1}\nnot json\n{"b":2}\n')
        self.assertEqual(len(records), 2)
        self.assertEqual(len(bad), 1)

    def test_non_object_record_is_bad(self):
        records, bad = read_jsonl("[1,2,3]\n")
        self.assertEqual(records, [])
        self.assertEqual(len(bad), 1)

    def test_blank_lines_ignored(self):
        records, bad = read_jsonl("\n\n{\"a\":1}\n\n")
        self.assertEqual(len(records), 1)
        self.assertEqual(bad, [])

    def test_write_then_read(self):
        records = [{"a": 1}, {"b": "中文"}]
        back, bad = read_jsonl(write_jsonl(records))
        self.assertEqual(back, records)
        self.assertEqual(bad, [])

    def test_write_empty(self):
        self.assertEqual(write_jsonl([]), "")


if __name__ == "__main__":
    unittest.main()
