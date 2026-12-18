#!/usr/bin/env python3
"""06 · 异常：重试风暴、无进展循环、工具错误聚类。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.analytics.anomalies import anomalies_report, detect_anomalies, no_progress_loop
from agentlens.contract.model import make_trace
from agentlens.demo import demo_spans


def main() -> int:
    spans = demo_spans()
    trace = make_trace(spans[0].trace_id, spans)
    loop = no_progress_loop(trace)
    print("无进展循环检查：", loop)
    items = detect_anomalies(spans, retry_threshold=3)
    print("检出 %d 条异常：" % len(items))
    for item in items:
        print("  -", item.get("kind"), {k: v for k, v in item.items() if k != "kind"})
    report = anomalies_report(spans)
    print("错误拆解：", report["errors"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
