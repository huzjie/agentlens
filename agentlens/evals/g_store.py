"""doctor 组：store —— SQLite 迁移与行映射。"""
from __future__ import annotations

import tempfile
import os

from ..contract.model import Span, SpanKind, StatusCode
from ..store.repo import SpanStore
from ..store.schema import SCHEMA_VERSION, apply_migrations, table_exists
from .registry import register


def _sample(trace_id: str = "t1") -> list:
    return [
        Span(trace_id=trace_id, span_id="s1", parent_span_id="",
             name="invoke_agent demo", kind=SpanKind.INTERNAL,
             start_ns=1_000_000, end_ns=9_000_000, status_code=StatusCode.OK,
             attributes={"gen_ai.operation.name": "invoke_agent",
                         "gen_ai.agent.name": "demo"}),
        Span(trace_id=trace_id, span_id="s2", parent_span_id="s1",
             name="chat gpt-4o", kind=SpanKind.CLIENT,
             start_ns=2_000_000, end_ns=5_000_000, status_code=StatusCode.OK,
             attributes={"gen_ai.operation.name": "chat",
                         "gen_ai.provider.name": "openai",
                         "gen_ai.request.model": "gpt-4o",
                         "gen_ai.usage.input_tokens": 100,
                         "gen_ai.usage.output_tokens": 20}),
    ]


@register("store", "SQLite 迁移与幂等导入")
def fresh_store_is_at_current_schema_version() -> tuple:
    store = SpanStore(":memory:")
    ok = store.schema_version() == SCHEMA_VERSION
    store.close()
    return ok, "user_version=%d" % SCHEMA_VERSION


@register("store")
def migration_is_idempotent() -> tuple:
    store = SpanStore(":memory:")
    first = apply_migrations(store.conn)
    second = apply_migrations(store.conn)
    store.close()
    return first == SCHEMA_VERSION and second == SCHEMA_VERSION, "重复迁移无副作用"


@register("store")
def core_tables_exist() -> tuple:
    store = SpanStore(":memory:")
    names = store.tables()
    store.close()
    return all(t in names for t in ("traces", "spans", "imports")), ",".join(names)


@register("store")
def insert_spans_is_idempotent() -> tuple:
    store = SpanStore(":memory:")
    spans = _sample()
    a, _ = store.insert_spans(spans)
    b, dup = store.insert_spans(spans)
    store.close()
    return a == 2 and b == 0 and dup == 2, "首次 %d 条，二次重复 %d 条" % (a, dup)


@register("store")
def update_existing_span_keeps_one_row() -> tuple:
    store = SpanStore(":memory:")
    store.insert_spans(_sample())
    spans = _sample()
    spans[1].attributes["gen_ai.usage.output_tokens"] = 99
    store.insert_spans(spans)
    count = store.span_count()
    got = [s for s in store.trace_spans("t1") if s.span_id == "s2"][0]
    store.close()
    return count == 2 and got.attributes.get("gen_ai.usage.output_tokens") == 99, \
        "补报属性后仍是 2 行，属性已更新"


@register("store")
def trace_roundtrip_keeps_hierarchy() -> tuple:
    store = SpanStore(":memory:")
    store.insert_spans(_sample())
    trace = store.get_trace("t1")
    ok = trace is not None and len(trace.spans) == 2 and \
        trace.root is not None and trace.root.span_id == "s1" and \
        trace.children.get("s1") == ["s2"]
    store.close()
    return ok, "父 s1 -> 子 s2 关系还原"


@register("store")
def imports_table_records_history() -> tuple:
    store = SpanStore(":memory:")
    store.insert_spans(_sample(), source="unit-test")
    rows = store.imports()
    store.close()
    return len(rows) == 1 and rows[0]["source"] == "unit-test", "imports 记录了来源"


@register("store")
def store_persists_across_reopen() -> tuple:
    path = os.path.join(tempfile.mkdtemp(prefix="agentlens-doc-"), "s.db")
    store = SpanStore(path)
    store.insert_spans(_sample())
    store.close()
    again = SpanStore(path)
    ok = again.span_count() == 2
    again.close()
    return ok, "重开文件库后数据仍在（%s）" % os.path.basename(path)
