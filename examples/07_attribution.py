#!/usr/bin/env python3
"""07 · 瓶颈归因：哪一条操作最贵、最慢、最该先动。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.analytics.attribution import attribute
from agentlens.contract.model import make_trace
from agentlens.demo import demo_spans


def main() -> int:
    spans = demo_spans()
    trace = make_trace(spans[0].trace_id, spans)
    result = attribute(trace, top=3)
    print("结论：", result["headline"])
    print("最慢操作：", result["slowest_operation"])
    print("成本：$%.6f，按操作：%s" % (result["cost_usd"], result["cost_by_operation"]))
    print("未知模型：", result["unknown_models"])
    print("Top 瓶颈：")
    for b in result["bottlenecks"]:
        print("  -", b)
    return 0


if __name__ == "__main__":
    sys.exit(main())
