from __future__ import annotations

import os
import shutil
import sqlite3
import tempfile
import unittest

from agentlens.contract.model import Span, SpanKind, StatusCode
from agentlens.store.codec import canonical_span_json, decode_attrs, encode_attrs
from agentlens.store.repo import SpanStore, list_trace_ids
from agentlens.store.schema import SCHEMA_VERSION, apply_migrations, table_exists


def sample(trace_id="t1", **over):
    spans = [
        Span(trace_id=trace_id, span_id="s1", parent_span_id="",
             name="invoke_agent demo", kind=SpanKind.INTERNAL,
             start_ns=1_000_000, end_ns=9_000_000, status_code=StatusCode.OK,
             attributes={"gen_ai.operation.name": "invoke_agent",
                         "gen_ai.agent.name": "demo"},
             resource={"service.name": "svc"}),
        Span(trace_id=trace_id, span_id="s2", parent_span_id="s1",
             name="chat gpt-4o", kind=SpanKind.CLIENT,
             start_ns=2_000_000, end_ns=5_000_000, status_code=StatusCode.OK,
             attributes={"gen_ai.operation.name": "chat",
                         "gen_ai.provider.name": "openai",
                         "gen_ai.request.model": "gpt-4o",
                         "gen_ai.usage.input_tokens": 100,
                         "gen_ai.usage.output_tokens": 20},
             resource={"service.name": "svc"}),
    ]
    for span in spans:
        for key, value in over.items():
            setattr(span, key, value)
    return spans


class TestSchema(unittest.TestCase):
    def test_fresh_db_at_latest_version(self):
        store = SpanStore(":memory:")
        self.assertEqual(store.schema_version(), SCHEMA_VERSION)
        store.close()

    def test_migration_is_idempotent(self):
        store = SpanStore(":memory:")
        self.assertEqual(apply_migrations(store.conn), SCHEMA_VERSION)
        self.assertEqual(apply_migrations(store.conn), SCHEMA_VERSION)
        store.close()

    def test_tables_exist(self):
        store = SpanStore(":memory:")
        names = store.tables()
        store.close()
        for table in ("traces", "spans", "imports"):
            self.assertIn(table, names)

    def test_table_columns_contains_expected(self):
        store = SpanStore(":memory:")
        cols = store.table_columns("spans")
        store.close()
        for col in ("trace_id", "span_id", "operation", "attributes_json",
                    "digest"):
            self.assertIn(col, cols)

    def test_table_exists_helper(self):
        conn = sqlite3.connect(":memory:")
        self.assertFalse(table_exists(conn, "nope"))
        conn.close()

    def test_migration_from_v0_runs(self):
        conn = sqlite3.connect(":memory:")
        self.assertEqual(apply_migrations(conn), 0)
        conn.close()


class TestCodec(unittest.TestCase):
    def test_attrs_roundtrip(self):
        attrs = {"a": 1, "b": [1, 2], "c": {"d": True}}
        self.assertEqual(decode_attrs(encode_attrs(attrs)), attrs)

    def test_decode_attrs_tolerates_bad_json(self):
        self.assertEqual(decode_attrs("{broken"), {})

    def test_decode_attrs_accepts_dict(self):
        self.assertEqual(decode_attrs({"x": 1}), {"x": 1})

    def test_decode_attrs_none(self):
        self.assertEqual(decode_attrs(None), {})

    def test_canonical_span_json_ignores_key_order(self):
        a = Span("t", "1", attributes={"b": 1, "a": 2})
        b = Span("t", "1", attributes={"a": 2, "b": 1})
        self.assertEqual(canonical_span_json(a), canonical_span_json(b))

    def test_canonical_span_json_changes_with_content(self):
        a = Span("t", "1", attributes={"a": 1})
        b = Span("t", "1", attributes={"a": 2})
        self.assertNotEqual(canonical_span_json(a), canonical_span_json(b))


class TestRepo(unittest.TestCase):
    def test_insert_and_count(self):
        store = SpanStore(":memory:")
        inserted, dup = store.insert_spans(sample())
        self.assertEqual((inserted, dup), (2, 0))
        self.assertEqual(store.span_count(), 2)
        self.assertEqual(store.trace_count(), 1)
        store.close()

    def test_insert_is_idempotent(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample())
        inserted, dup = store.insert_spans(sample())
        store.close()
        self.assertEqual((inserted, dup), (0, 2))

    def test_update_keeps_single_row(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample())
        spans = sample()
        spans[1].attributes["gen_ai.usage.output_tokens"] = 999
        store.insert_spans(spans)
        got = [s for s in store.trace_spans("t1") if s.span_id == "s2"][0]
        count = store.span_count()
        store.close()
        self.assertEqual(count, 2)
        self.assertEqual(got.attributes["gen_ai.usage.output_tokens"], 999)

    def test_empty_insert(self):
        store = SpanStore(":memory:")
        self.assertEqual(store.insert_spans([]), (0, 0))
        store.close()

    def test_get_trace_hierarchy(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample())
        trace = store.get_trace("t1")
        store.close()
        self.assertIsNotNone(trace)
        self.assertEqual(trace.root.span_id, "s1")
        self.assertEqual(trace.children["s1"], ["s2"])

    def test_get_missing_trace_returns_none(self):
        store = SpanStore(":memory:")
        self.assertIsNone(store.get_trace("nope"))
        store.close()

    def test_trace_spans_sorted_by_start(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample())
        spans = store.trace_spans("t1")
        store.close()
        self.assertEqual([s.span_id for s in spans], ["s1", "s2"])

    def test_all_spans_filter_operation(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample())
        spans = store.all_spans(operation="chat")
        store.close()
        self.assertEqual(len(spans), 1)
        self.assertEqual(spans[0].name, "chat gpt-4o")

    def test_all_spans_filter_service(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample())
        spans = store.all_spans(service="svc")
        store.close()
        self.assertEqual(len(spans), 2)

    def test_all_spans_filter_trace_id(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample("t1"))
        store.insert_spans(sample("t2"))
        spans = store.all_spans(trace_id="t2")
        store.close()
        self.assertEqual(len(spans), 2)

    def test_list_traces_limit(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample("t1"))
        store.insert_spans(sample("t2"))
        rows = store.list_traces(limit=1)
        store.close()
        self.assertEqual(len(rows), 1)

    def test_traces_table_aggregates(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample())
        row = store.list_traces()[0]
        store.close()
        self.assertEqual(row["span_count"], 2)
        self.assertEqual(row["start_ns"], 1_000_000)
        self.assertEqual(row["end_ns"], 9_000_000)

    def test_imports_recorded(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample(), source="unit", note="hello")
        rows = store.imports()
        store.close()
        self.assertEqual(rows[0]["source"], "unit")
        self.assertEqual(rows[0]["note"], "hello")
        self.assertEqual(rows[0]["spans"], 2)

    def test_iter_traces_yields_objects(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample())
        traces = list(store.iter_traces())
        store.close()
        self.assertEqual(len(traces), 1)
        self.assertEqual(traces[0].trace_id, "t1")

    def test_iter_traces_filter_trace_id(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample("t1"))
        store.insert_spans(sample("t2"))
        traces = list(store.iter_traces(trace_id="t2"))
        store.close()
        self.assertEqual([t.trace_id for t in traces], ["t2"])

    def test_span_attributes_survive_storage(self):
        store = SpanStore(":memory:")
        spans = sample()
        spans[1].attributes["gen_ai.response.finish_reasons"] = ["stop"]
        store.insert_spans(spans)
        got = [s for s in store.trace_spans("t1") if s.span_id == "s2"][0]
        store.close()
        self.assertEqual(got.attributes["gen_ai.response.finish_reasons"], ["stop"])

    def test_events_survive_storage(self):
        store = SpanStore(":memory:")
        spans = sample()
        spans[0].events = [{"timeUnixNano": "1", "name": "e", "attributes": {"k": 1}}]
        store.insert_spans(spans)
        got = store.trace_spans("t1")[0]
        store.close()
        self.assertEqual(got.events[0]["name"], "e")

    def test_error_span_counted_in_list(self):
        store = SpanStore(":memory:")
        spans = sample()
        spans[1].status_code = StatusCode.ERROR
        store.insert_spans(spans)
        row = store.list_traces()[0]
        store.close()
        self.assertEqual(row["error_spans"], 1)

    def test_list_trace_ids(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample("t1"))
        ids = list_trace_ids(store)
        store.close()
        self.assertEqual(ids, ["t1"])

    def test_file_backed_store_persists(self):
        tmp = tempfile.mkdtemp(prefix="agentlens-t-")
        try:
            path = os.path.join(tmp, "s.db")
            store = SpanStore(path)
            store.insert_spans(sample())
            store.close()
            again = SpanStore(path)
            self.assertEqual(again.span_count(), 2)
            again.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_close_then_reopen_in_memory_is_fresh(self):
        store = SpanStore(":memory:")
        store.insert_spans(sample())
        store.close()
        fresh = SpanStore(":memory:")
        self.assertEqual(fresh.span_count(), 0)
        fresh.close()


if __name__ == "__main__":
    unittest.main()
