#!/usr/bin/env python3
"""09 · SQLite 存储：迁移、幂等去重、trace 聚合。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import os
import sys
import tempfile

from agentlens.contract.model import make_trace
from agentlens.demo import demo_spans
from agentlens.store.repo import SpanStore
from agentlens.store.schema import SCHEMA_VERSION


def main() -> int:
    fd, path = tempfile.mkstemp(suffix=".db")
    os.close(fd)
    try:
        store = SpanStore(path)
        print("schema 版本：", store.schema_version(), "（常量 %d）" % SCHEMA_VERSION)
        spans = demo_spans()
        first = store.insert_spans(spans)
        print("首次写入：inserted=%d duplicate=%d" % first)
        again = store.insert_spans(spans)
        print("重复写入（应去重）：inserted=%d duplicate=%d" % again)
        print("span 数 = %d，trace 数 = %d" % (store.span_count(), store.trace_count()))
        trace = make_trace(spans[0].trace_id, store.trace_spans(spans[0].trace_id))
        print("trace 结构：%d 条 span，%.2f ms，根=%s"
              % (len(trace.spans), trace.duration_ms, trace.root.name if trace.root else "-"))
        print("表：", store.tables())
        store.close()
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
