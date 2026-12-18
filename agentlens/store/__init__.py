"""存储层：SQLite 单文件 + 按月分区查询（物理上按 trace 的月份建索引）。"""

from .schema import SCHEMA_VERSION, apply_migrations, table_exists
from .codec import encode_attrs, decode_attrs, canonical_span_json
from .repo import SpanStore, trace_as_spans, list_trace_ids

__all__ = ["SCHEMA_VERSION", "apply_migrations", "table_exists",
           "encode_attrs", "decode_attrs", "canonical_span_json",
           "SpanStore", "trace_as_spans", "list_trace_ids"]
