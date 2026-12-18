#!/usr/bin/env python3
"""03 · 符合性评分：看一条 trace 的等级分布与最差的几条。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.contract.model import make_trace
from agentlens.demo import demo_spans
from agentlens.semconv.conformance import grade_spans


def main() -> int:
    spans = demo_spans()
    trace = make_trace(spans[0].trace_id, spans)
    report = grade_spans(trace.spans)
    print("平均分 %.2f，等级 %s，共 %d 条" % (report["average"], report["grade"], report["total"]))
    print("等级分布：", report["by_grade"])
    for op, item in sorted(report["by_operation"].items()):
        print("  %-14s n=%d avg=%.1f worst=%.1f" % (op, item["count"], item["score"], item["worst"]))
    print("\n最差 top3：")
    for item in report["worst"][:3]:
        print("  %-28s %.1f %s" % (item["span_name"], item["score"], item["grade"]))
        for finding in item["findings"][:3]:
            print("     - [%s] %s" % (finding["severity"], finding["detail"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
