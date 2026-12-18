#!/usr/bin/env python3
"""05 · 延迟：最近秩分位数 + self time（只减直接子 span，否则会减出负数）。"""
from __future__ import annotations

import os as _os
import sys as _sys

_ROOT = _os.path.dirname(_os.path.dirname(_os.path.abspath(__file__)))
if _ROOT not in _sys.path:
    _sys.path.insert(0, _ROOT)

import sys

from agentlens.analytics.latency import percentile, self_time_ms, summarize_latency
from agentlens.contract.model import make_trace
from agentlens.demo import demo_spans


def main() -> int:
    samples = [1.0, 2.0, 4.0, 8.0, 16.0]
    for p in (0.5, 0.9, 0.95, 0.99):
        print("p%-2d = %.1f" % (int(p * 100), percentile(samples, p)))
    print("汇总：", summarize_latency(samples))

    spans = demo_spans()
    trace = make_trace(spans[0].trace_id, spans)
    root = next(s for s in trace.spans if s.is_root)
    print("根 span 时长 %.2f ms，self %.2f ms" % (
        root.duration_ms, self_time_ms(root, trace)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
